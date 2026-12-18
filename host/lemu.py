# SPDX-License-Identifier: MIT
"""@package lemu
@brief Runs single functions of Google's firmware in a SPARC V8 emulator and
logs what they do to the hardware.

The Myriad's LEON cores are little-endian. Google's image is loaded from
private/seg.pkl (host/mkseg.py). Memory below 0x70000000 counts as hardware:
every load and store there is logged, loads return the value last stored
(or one given in @p hw). Integer unit and the FPU (IEEE single and double;
a double is 8 little-endian bytes, its low word in the even register). No
traps.

Usage as a library:
    emu = Emulator(hw={0x30c00254: 1})
    result = emu.call(0x80404500, [struct_address])
    for kind, addr, value, pc in emu.log: ...
"""

import math
import struct

from fwimage import SEGMENTS

## Return address that ends call().
EXIT = 0xFFFFFFF0
## Start of the stack used by call() (grows down).
STACK = 0x9F000000
## Everything below this address is hardware.
HW_END = 0x70000000


class EmulatorError(Exception):
    """An instruction or situation the emulator does not handle."""


def _f32(bits):
    """@brief 32 bits -> single-precision float."""
    return struct.unpack("<f", struct.pack("<I", bits & 0xFFFFFFFF))[0]


def _bits32(x):
    """@brief Float -> its 32 bits in single precision (too large: infinity)."""
    try:
        return struct.unpack("<I", struct.pack("<f", x))[0]
    except OverflowError:
        return 0xFF800000 if x < 0 else 0x7F800000


def _f64(lo, hi):
    """@brief Register pair (low word, high word) -> double."""
    return struct.unpack("<d", struct.pack("<II", lo & 0xFFFFFFFF, hi & 0xFFFFFFFF))[0]


def _bits64(x):
    """@brief Double -> (low word, high word)."""
    return struct.unpack("<II", struct.pack("<d", x))


def _to_int(x):
    """@brief Float to int32, towards zero; out of range and NaN saturate as on SPARC."""
    if math.isnan(x):
        return 0x7FFFFFFF
    return max(min(int(x), 0x7FFFFFFF), -0x80000000) & 0xFFFFFFFF


## FBfcc conditions: the fcc values (0 =, 1 <, 2 >, 3 unordered) for which the branch is taken.
FB_TAKEN = (
    (),
    (1, 2, 3),
    (1, 2),
    (1, 3),
    (1,),
    (2, 3),
    (2,),
    (3,),
    (0, 1, 2, 3),
    (0,),
    (0, 3),
    (0, 2),
    (0, 2, 3),
    (0, 1),
    (0, 1, 3),
    (0, 1, 2),
)


def _s32(x):
    """@brief 32 bits -> signed int."""
    x &= 0xFFFFFFFF
    return x - (1 << 32) if x & 0x80000000 else x


class Emulator:
    """SPARC V8 integer unit with a flat memory."""

    def __init__(self, hw=None, max_steps=5000000):
        """@brief Load Google's image.

        @param hw        {address: value} returned by hardware loads that were never stored
        @param max_steps steps before call() gives up
        """
        self.pages = {}
        for addr, data, _ in SEGMENTS:
            self.write_bytes(addr, bytes(data))
        self.hw = dict(hw or {})
        self.hw_state = {}
        self.log = []
        self.max_steps = max_steps
        self.calls = []

    # ---- memory

    def _page(self, addr):
        """@brief The 4 KiB page holding @p addr (created on first use)."""
        page = self.pages.get(addr >> 12)
        if page is None:
            page = self.pages[addr >> 12] = bytearray(4096)
        return page

    def write_bytes(self, addr, data):
        """@brief Write bytes to memory (no hardware logging)."""
        for i, b in enumerate(data):
            self._page(addr + i)[(addr + i) & 0xFFF] = b

    def read_bytes(self, addr, n):
        """@brief Read @p n bytes of memory (no hardware logging)."""
        return bytes(self._page(addr + i)[(addr + i) & 0xFFF] for i in range(n))

    def load(self, addr, size, signed=False):
        """@brief Load @p size bytes (1, 2, 4) at @p addr."""
        if addr % size:
            raise EmulatorError("unaligned load %08x at %08x" % (addr, self.pc))
        if addr < HW_END:
            value = self.hw_state.get(addr & ~3, self.hw.get(addr & ~3, 0))
            if callable(value):
                value = value(self)
            value = (value >> (8 * (addr & 3))) & ((1 << (8 * size)) - 1)
            self.log.append(("r", addr, value, self.pc))
        else:
            value = int.from_bytes(self.read_bytes(addr, size), "little")
        if signed and value >> (8 * size - 1):
            value -= 1 << (8 * size)
        return value & 0xFFFFFFFF

    def store(self, addr, size, value):
        """@brief Store the low @p size bytes of @p value at @p addr."""
        if addr % size:
            raise EmulatorError("unaligned store %08x at %08x" % (addr, self.pc))
        value &= (1 << (8 * size)) - 1
        if addr < HW_END:
            self.log.append(("w", addr, value, self.pc))
            word = self.hw_state.get(addr & ~3, 0)
            shift = 8 * (addr & 3)
            mask = ((1 << (8 * size)) - 1) << shift
            self.hw_state[addr & ~3] = (word & ~mask) | (value << shift)
        else:
            self.write_bytes(addr, value.to_bytes(size, "little"))

    # ---- registers: globals, and windows of (ins, locals, outs); outs are the next window's ins

    def reg(self, r):
        """@brief Integer register @p r (0..31: %g, %o, %l, %i) of the current window."""
        if r == 0:
            return 0
        if r < 8:
            return self.g[r]
        ins, locs, outs = self.win[-1]
        return (outs, locs, ins)[(r - 8) // 8][r & 7]

    def set_reg(self, r, v):
        """@brief Set integer register @p r of the current window (%g0 stays 0)."""
        v &= 0xFFFFFFFF
        if r == 0:
            return
        if r < 8:
            self.g[r] = v
            return
        ins, locs, outs = self.win[-1]
        (outs, locs, ins)[(r - 8) // 8][r & 7] = v

    # ---- running

    def call(self, fn, args=(), stubs=None):
        """@brief Call @p fn with arguments (from the 7th on, on the stack); returns %o0.

        @param fn    address of the function in Google's image
        @param args  its arguments (32-bit values)
        @param stubs {address: python function(emulator) -> return value}: these
                     functions are not emulated, their call returns at once
        """
        self.g = [0] * 8
        outs = [0] * 8
        for i, a in enumerate(args):
            if i < 6:
                outs[i] = a & 0xFFFFFFFF
            else:  # SPARC ABI: argument 7 and up at %sp + 0x5c
                self.store(STACK + 0x5C + 4 * (i - 6), 4, a)
        outs[6] = STACK
        outs[7] = EXIT - 8
        self.win = [([0] * 8, [0] * 8, outs)]
        self.y = 0
        self.icc = 0  # N Z V C as bits 3..0
        self.f = [0] * 32  # FPU registers as 32-bit words
        self.fcc = 0
        self.fsr = 0
        self.pc, self.npc = fn, fn + 4
        stubs = stubs or {}
        steps = 0
        while self.pc != EXIT:
            steps += 1
            if steps > self.max_steps:
                raise EmulatorError("too many steps, pc %08x" % self.pc)
            if self.pc in stubs:
                self.set_reg(8, stubs[self.pc](self))
                ret = self.reg(15) + 8
                self.pc, self.npc = ret, ret + 4
                continue
            self.step()
        self.steps = steps
        return self.reg(8)

    def _cc_add(self, a, b, r, carry_in=0):
        """@brief Integer condition codes after an addition @p r = @p a + @p b (+ carry)."""
        n = (r >> 31) & 1
        z = (r & 0xFFFFFFFF) == 0
        v = ((~(a ^ b) & (a ^ r)) >> 31) & 1
        c = 1 if a + b + carry_in > 0xFFFFFFFF else 0
        self.icc = n << 3 | z << 2 | v << 1 | c

    def _cc_sub(self, a, b, r, borrow=0):
        """@brief Integer condition codes after a subtraction @p r = @p a - @p b (- borrow)."""
        n = (r >> 31) & 1
        z = (r & 0xFFFFFFFF) == 0
        v = (((a ^ b) & (a ^ r)) >> 31) & 1
        c = 1 if b + borrow > a else 0
        self.icc = n << 3 | z << 2 | v << 1 | c

    def _cc_logic(self, r):
        """@brief Integer condition codes after a logic operation (V and C cleared)."""
        self.icc = ((r >> 31) & 1) << 3 | ((r & 0xFFFFFFFF) == 0) << 2

    def _cond(self, cond):
        """@brief Is Bicc condition @p cond (0..15) true for the current condition codes?"""
        n, z, v, c = (self.icc >> 3) & 1, (self.icc >> 2) & 1, (self.icc >> 1) & 1, self.icc & 1
        base = (
            False,  # never
            z,  # e
            z or (n ^ v),  # le
            n ^ v,  # l
            c or z,  # leu
            c,  # cs
            n,  # neg
            v,  # vs
        )[cond & 7]
        return bool(base) ^ bool(cond & 8) if cond & 7 else bool(cond & 8)

    def step(self):
        """@brief Run one instruction (with SPARC delayed branches: pc, npc)."""
        w = self.load(self.pc, 4) if self.pc >= HW_END else None
        if w is None:
            raise EmulatorError("executing hardware address %08x" % self.pc)
        op = w >> 30
        rd = (w >> 25) & 31
        pc, npc = self.pc, self.npc
        nnpc = npc + 4
        if op == 1:  # call
            self.set_reg(15, pc)
            self.calls.append((pc, (pc + ((w & 0x3FFFFFFF) << 2)) & 0xFFFFFFFF))
            nnpc = (pc + ((w & 0x3FFFFFFF) << 2)) & 0xFFFFFFFF
        elif op == 0:
            op2 = (w >> 22) & 7
            if op2 == 4:  # sethi
                self.set_reg(rd, (w & 0x3FFFFF) << 10)
            elif op2 in (2, 6):  # Bicc, FBfcc
                cond = (w >> 25) & 15
                annul = (w >> 29) & 1
                disp = w & 0x3FFFFF
                if disp & 0x200000:
                    disp -= 0x400000
                taken = self._cond(cond) if op2 == 2 else self.fcc in FB_TAKEN[cond]
                if taken:
                    nnpc = (pc + 4 * disp) & 0xFFFFFFFF
                    if annul and cond == 8:  # ba,a: skip the delay slot
                        self.pc, self.npc = nnpc, nnpc + 4
                        return
                elif annul:
                    self.pc, self.npc = npc + 4, npc + 8
                    return
            elif op2 == 0:
                raise EmulatorError("unimp %08x at %08x" % (w, pc))
            else:
                raise EmulatorError("op2 %d at %08x" % (op2, pc))
        else:
            op3 = (w >> 19) & 63
            rs1 = (w >> 14) & 31
            a = self.reg(rs1)
            if (w >> 13) & 1:
                b = w & 0x1FFF
                if b & 0x1000:
                    b -= 0x2000
                b &= 0xFFFFFFFF
            else:
                b = self.reg(w & 31)
            if op == 2 and op3 in (0x34, 0x35):
                self._fpop(op3, rd, rs1, w)
            elif op == 2:
                nnpc = self._alu(op3, rd, a, b, pc, npc, nnpc, w)
            else:
                self._mem(op3, rd, (a + b) & 0xFFFFFFFF, w)
        self.pc, self.npc = npc, nnpc

    def _alu(self, op3, rd, a, b, pc, npc, nnpc, w):
        """@brief Format 3 arithmetic, logic, shift, jmpl, save and restore; returns the new npc."""
        r = None
        if op3 in (0x00, 0x10):  # add
            r = a + b
            if op3 & 0x10:
                self._cc_add(a, b, r & 0xFFFFFFFF)
        elif op3 in (0x08, 0x18):  # addx
            c = self.icc & 1
            r = a + b + c
            if op3 & 0x10:
                self._cc_add(a, b, r & 0xFFFFFFFF, c)
        elif op3 in (0x04, 0x14):  # sub
            r = a - b
            if op3 & 0x10:
                self._cc_sub(a, b, r & 0xFFFFFFFF)
        elif op3 in (0x0C, 0x1C):  # subx
            c = self.icc & 1
            r = a - b - c
            if op3 & 0x10:
                self._cc_sub(a, b, r & 0xFFFFFFFF, c)
        elif op3 & 0x2F in (0x01, 0x02, 0x03, 0x05, 0x06, 0x07) and op3 < 0x20:
            kind = op3 & 7
            r = {1: a & b, 2: a | b, 3: a ^ b, 5: a & ~b, 6: a | ~b, 7: ~(a ^ b)}[kind] & 0xFFFFFFFF
            if op3 & 0x10:
                self._cc_logic(r)
        elif op3 in (0x0A, 0x1A):  # umul
            p = a * b
            self.y = (p >> 32) & 0xFFFFFFFF
            r = p & 0xFFFFFFFF
            if op3 & 0x10:
                self._cc_logic(r)
        elif op3 in (0x0B, 0x1B):  # smul
            p = _s32(a) * _s32(b)
            self.y = (p >> 32) & 0xFFFFFFFF
            r = p & 0xFFFFFFFF
            if op3 & 0x10:
                self._cc_logic(r)
        elif op3 in (0x0E, 0x1E):  # udiv
            if b == 0:
                raise EmulatorError("division by zero at %08x" % pc)
            q = min(((self.y << 32) | a) // b, 0xFFFFFFFF)
            r = q
            if op3 & 0x10:
                self._cc_logic(r)
        elif op3 in (0x0F, 0x1F):  # sdiv
            if b == 0:
                raise EmulatorError("division by zero at %08x" % pc)
            n = _s32(self.y) << 32 | a
            q = abs(n) // abs(_s32(b)) * (1 if (n < 0) == (_s32(b) < 0) else -1)
            r = max(min(q, 0x7FFFFFFF), -0x80000000) & 0xFFFFFFFF
            if op3 & 0x10:
                self._cc_logic(r)
        elif op3 == 0x25:  # sll
            r = (a << (b & 31)) & 0xFFFFFFFF
        elif op3 == 0x26:  # srl
            r = a >> (b & 31)
        elif op3 == 0x27:  # sra
            r = (_s32(a) >> (b & 31)) & 0xFFFFFFFF
        elif op3 == 0x28:  # rd %y (rs1 = 0); stbar is rd %asr15
            r = self.y if ((w >> 14) & 31) == 0 else None
            if r is None:
                return nnpc
        elif op3 == 0x30:  # wr %y
            if rd == 0:
                self.y = (a ^ b) & 0xFFFFFFFF
            return nnpc
        elif op3 == 0x38:  # jmpl
            self.set_reg(rd, pc)
            return (a + b) & 0xFFFFFFFF
        elif op3 == 0x3C:  # save
            r = (a + b) & 0xFFFFFFFF
            ins = self.win[-1][2]
            self.win.append((ins, [0] * 8, [0] * 8))
        elif op3 == 0x3D:  # restore
            r = (a + b) & 0xFFFFFFFF
            if len(self.win) < 2:
                raise EmulatorError("restore without save at %08x" % pc)
            self.win.pop()
        else:
            raise EmulatorError("ALU op3 %#x at %08x" % (op3, pc))
        self.set_reg(rd, r)
        return nnpc

    def _mem(self, op3, rd, addr, w):
        """@brief Format 3 loads and stores (integer and FPU) at @p addr."""
        if op3 == 0x00:
            self.set_reg(rd, self.load(addr, 4))
        elif op3 == 0x01:
            self.set_reg(rd, self.load(addr, 1))
        elif op3 == 0x02:
            self.set_reg(rd, self.load(addr, 2))
        elif op3 == 0x09:
            self.set_reg(rd, self.load(addr, 1, True))
        elif op3 == 0x0A:
            self.set_reg(rd, self.load(addr, 2, True))
        elif op3 == 0x03:  # ldd: even register gets the lower address
            self.set_reg(rd & ~1, self.load(addr, 4))
            self.set_reg(rd | 1, self.load(addr + 4, 4))
        elif op3 == 0x04:
            self.store(addr, 4, self.reg(rd))
        elif op3 == 0x05:
            self.store(addr, 1, self.reg(rd))
        elif op3 == 0x06:
            self.store(addr, 2, self.reg(rd))
        elif op3 == 0x07:  # std
            self.store(addr, 4, self.reg(rd & ~1))
            self.store(addr + 4, 4, self.reg(rd | 1))
        elif op3 == 0x20:  # ldf
            self.f[rd] = self.load(addr, 4)
        elif op3 == 0x23:  # lddf
            self.f[rd & ~1] = self.load(addr, 4)
            self.f[rd | 1] = self.load(addr + 4, 4)
        elif op3 == 0x24:  # stf
            self.store(addr, 4, self.f[rd])
        elif op3 == 0x27:  # stdf
            self.store(addr, 4, self.f[rd & ~1])
            self.store(addr + 4, 4, self.f[rd | 1])
        elif op3 == 0x21:  # ldfsr
            self.fsr = self.load(addr, 4)
            self.fcc = (self.fsr >> 10) & 3
        elif op3 == 0x25:  # stfsr
            self.store(addr, 4, (self.fsr & ~(3 << 10)) | self.fcc << 10)
        elif op3 == 0x0D:  # ldstub
            self.set_reg(rd, self.load(addr, 1))
            self.store(addr, 1, 0xFF)
        else:
            raise EmulatorError("memory op3 %#x at %08x" % (op3, self.pc))

    # ---- FPU

    def _fs(self, r):
        """@brief FPU register @p r as single."""
        return _f32(self.f[r])

    def _fd(self, r):
        """@brief FPU register pair @p r as double."""
        return _f64(self.f[r & ~1], self.f[r | 1])

    def _set_fs(self, r, x):
        """@brief Store a single (rounded) in FPU register @p r."""
        self.f[r] = _bits32(x)

    def _set_fd(self, r, x):
        """@brief Store a double in FPU register pair @p r."""
        self.f[r & ~1], self.f[r | 1] = _bits64(x)

    def _fpop(self, op3, rd, rs1, w):
        """@brief FPop1 (arithmetic, conversions) and FPop2 (compares)."""
        opf = (w >> 5) & 0x1FF
        rs2 = w & 31
        if op3 == 0x35:
            if opf in (0x51, 0x55):
                x, y = self._fs(rs1), self._fs(rs2)
            elif opf in (0x52, 0x56):
                x, y = self._fd(rs1), self._fd(rs2)
            else:
                raise EmulatorError("FPop2 opf %#x at %08x" % (opf, self.pc))
            self.fcc = 3 if math.isnan(x) or math.isnan(y) else 0 if x == y else 1 if x < y else 2
            return
        s1, s2 = self._fs(rs1), self._fs(rs2)
        d1, d2 = self._fd(rs1), self._fd(rs2)

        def div(x, y):
            """@brief IEEE division, including division by zero."""
            if y == 0:
                return (
                    math.nan
                    if x == 0 or math.isnan(x)
                    else math.copysign(math.inf, x) * math.copysign(1, y)
                )
            return x / y

        single = {
            0x41: lambda: s1 + s2,
            0x45: lambda: s1 - s2,
            0x49: lambda: s1 * s2,
            0x4D: lambda: div(s1, s2),
            0x29: lambda: math.sqrt(s2),
            0xC4: lambda: float(_s32(self.f[rs2])),  # fitos
            0xC6: lambda: d2,  # fdtos
        }
        double = {
            0x42: lambda: d1 + d2,
            0x46: lambda: d1 - d2,
            0x4A: lambda: d1 * d2,
            0x4E: lambda: div(d1, d2),
            0x2A: lambda: math.sqrt(d2),
            0x69: lambda: s1 * s2,  # fsmuld
            0xC8: lambda: float(_s32(self.f[rs2])),  # fitod
            0xC9: lambda: s2,  # fstod
        }
        if opf == 0x01:  # fmovs
            self.f[rd] = self.f[rs2]
        elif opf == 0x05:  # fnegs
            self.f[rd] = self.f[rs2] ^ 0x80000000
        elif opf == 0x09:  # fabss
            self.f[rd] = self.f[rs2] & 0x7FFFFFFF
        elif opf in single:
            self._set_fs(rd, single[opf]())
        elif opf in double:
            self._set_fd(rd, double[opf]())
        elif opf == 0xD1:  # fstoi
            self.f[rd] = _to_int(s2)
        elif opf == 0xD2:  # fdtoi
            self.f[rd] = _to_int(d2)
        else:
            raise EmulatorError("FPop1 opf %#x at %08x" % (opf, self.pc))


def put_struct(emu, addr, words):
    """@brief Write 32-bit words to emulator memory."""
    emu.write_bytes(addr, struct.pack("<%dI" % len(words), *[w & 0xFFFFFFFF for w in words]))
