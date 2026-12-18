# SPDX-License-Identifier: MIT
"""@package emu2
@brief Emulates a LEON program including the pulse wire, the SPI slave and
the SPI DMA, for leon/dump1.c, leon/spidump.c and the SPI monitor.

Time is counted in delay loop turns. The ready/pulse wire (chip GPIO 1) is
recorded as edges (time, level), like kit/rx.c records them on the Pi.
"""

## Load address of the LEON program.
BASE = 0x70180000
## SHAVE 0 registers.
SHAVE0 = 0x20F00000


def f1(mem, arg):
    """@brief Model of shave/src/f1.c: (7 n^2 + 3) XOR 0x5A5A."""
    return (arg * arg * 7 + 3) ^ 0x5A5A


def run(words, memory, shave_fn=f1, spi=None):
    """@brief Emulate until the chip resets itself or loops forever.

    @param words    LEON instruction words, loaded at BASE
    @param memory   {address: word} loaded by the boot stream
    @param shave_fn SHAVE model: new i18 = shave_fn(memory, i18)
    @param spi      list of requests (bytes) the Pi sends; the next one
                    arrives whenever the ready wire goes high. Bytes the chip
                    sends are collected in run.sent.
    @return ("reset" or "loop", edges of the ready wire)
    """
    run.sent = bytearray()
    requests = [list(m) for m in (spi or [])]
    rx_fifo = []
    mem = dict(memory)
    mem.update(
        {
            0x20EF0020: 0x7FF8,
            0x20EF0024: 0xF8007,
            0x20EF0028: 0xF8007,
            0x20EF002C: 0xFF6F8007,
            0x20FC0050: 0xABC,
        }
    )
    regs = [0] * 32
    windows = []
    pc, npc = BASE, BASE + 4
    zero = neg = carry = overflow = 0
    now = 0
    edges = [(0, 1)]
    steps = 0

    def load(addr):
        if spi is not None and addr == 0x20E40028:  # SPI status: send FIFO empty, receive data?
            return 6 | (8 if rx_fifo else 0)
        if spi is not None and addr == 0x20E40060:  # SPI data
            return rx_fifo.pop(0)
        return mem.get(addr, 0)

    def store(addr, val):
        mem[addr] = val
        if addr == 0x20E40060:
            run.sent.append(val & 255)
        if addr == 0x202003A0:  # DMA channel enable: a started block is done at once
            for ch in (0, 1):
                if val >> ch & 1 and val >> ch & 0x100:
                    regs_ch = 0x20200000 + 0x58 * ch
                    src, dst, count = mem[regs_ch], mem[regs_ch + 8], mem[regs_ch + 0x1C]
                    for i in range(count):
                        if ch == 0:  # SPI to memory
                            byte = rx_fifo.pop(0)
                            p = dst + i
                            word = mem.get(p & ~3, 0) & ~(255 << 8 * (p & 3))
                            mem[p & ~3] = word | byte << 8 * (p & 3)
                        else:  # memory to SPI
                            p = src + i
                            run.sent.append(mem.get(p & ~3, 0) >> 8 * (p & 3) & 255)
                    mem[0x202002C0] = mem.get(0x202002C0, 0) | 1 << ch
        if addr == 0x20200338:  # clear transfer done
            mem[0x202002C0] = mem.get(0x202002C0, 0) & ~val
        if addr == 0x20E30080 and val & 2 and edges[-1][1]:  # wire low
            edges.append((now, 0))
        if addr == 0x20E30060 and val & 2:  # wire high: the Pi sends the next request
            if not rx_fifo and requests:
                rx_fifo.extend(requests.pop(0))
            if not edges[-1][1]:
                edges.append((now, 1))
        if addr == 0x20EF0024 and val & 8:
            mem[0x20EF002C] |= 8  # power island reports "on"
        if addr == SHAVE0 + 0x1000 and val == 0x800:  # SHAVE started: run the model, stop
            arg = mem[SHAVE0 + 0x11C8]
            mem[SHAVE0 + 0x11C8] = shave_fn(mem, arg)
            mem[SHAVE0 + 0x1004] = 1
            mem[SHAVE0 + 0x105C] = 0x1000 | 31 << 13

    while True:
        steps += 1
        assert steps < 5e7
        w = words[(pc - BASE) // 4]
        nxt = npc + 4
        annul = False
        op = w >> 30
        rd = (w >> 25) & 31
        op3 = (w >> 19) & 63
        a = regs[(w >> 14) & 31]
        simm = w & 0x1FFF
        simm = simm - 0x2000 if simm & 0x1000 else simm
        b = (simm if (w >> 13) & 1 else regs[w & 31]) & 0xFFFFFFFF
        val = None
        if op == 0:
            op2 = (w >> 22) & 7
            if op2 == 4:  # sethi
                val = (w & 0x3FFFFF) << 10
            elif op2 == 2:  # branch on integer condition codes
                cond = (w >> 25) & 15
                an = (w >> 29) & 1
                disp = w & 0x3FFFFF
                disp = disp - 0x400000 if disp & 0x200000 else disp
                target = pc + 4 * disp
                tests = [
                    0,
                    zero,
                    zero or neg != overflow,
                    neg != overflow,
                    carry or zero,
                    carry,
                    neg,
                    overflow,
                ]
                take = bool(tests[cond & 7]) != bool(cond & 8)
                if take:
                    nxt = target
                if target == pc and take:
                    return "loop", edges
                annul = an and (cond in (0, 8) or not take)
            else:
                raise SystemExit("op2 %d at %x" % (op2, pc))
        elif op == 1:  # call
            regs[15] = pc
            nxt = (pc + 4 * (w & 0x3FFFFFFF)) & 0xFFFFFFFF
        elif op == 2:
            if op3 in (0x3C, 0x3D):
                val = (a + b) & 0xFFFFFFFF
                if op3 == 0x3C:  # save
                    windows.append(regs[16:32])
                    assert len(windows) < 6
                    regs[24:32] = regs[8:16]
                    regs[8:24] = [0] * 16
                else:  # restore
                    regs[8:16] = regs[24:32]
                    regs[16:32] = windows.pop()
            elif op3 == 0x38:  # jmpl
                nxt = (a + b) & 0xFFFFFFFF
                val = pc
            elif op3 == 0x25:
                val = (a << (b & 31)) & 0xFFFFFFFF
            elif op3 == 0x26:
                val = a >> (b & 31)
            elif op3 in (0x0A, 0x0B):  # umul, smul (low word)
                val = (a * b) & 0xFFFFFFFF
            elif op3 < 0x20:
                kind = op3 & 15
                if kind in (8, 12):
                    raise SystemExit("carry op")
                full = {
                    0: a + b,
                    1: a & b,
                    2: a | b,
                    3: a ^ b,
                    4: a - b,
                    5: a & ~b,
                    6: a | ~b,
                    7: a ^ ~b,
                }[kind]
                val = full & 0xFFFFFFFF
                if op3 & 16:  # sets condition codes
                    zero = val == 0
                    neg = val >> 31
                    carry = (full > 0xFFFFFFFF) if kind == 0 else (a < b if kind == 4 else 0)
                    if kind == 0:
                        overflow = ((~(a ^ b) & (a ^ val)) >> 31) & 1
                    elif kind == 4:
                        overflow = (((a ^ b) & (a ^ val)) >> 31) & 1
                    else:
                        overflow = 0
                    if kind == 4 and b == 1 and words[(npc - BASE) // 4] == 0x12BFFFFF:
                        # delay loop (subcc x, 1, x; bne -1): run it in one go
                        now += a
                        val = 0
                        zero, neg, carry, overflow = True, 0, 0, 0
            else:
                raise SystemExit("op3 %x at %x" % (op3, pc))
        else:
            addr = (a + b) & 0xFFFFFFFF
            assert addr % 4 == 0
            if op3 == 0:  # ld
                val = load(addr)
            elif op3 == 4:  # st
                if addr == 0x10F00020:
                    return "reset", edges
                store(addr, regs[rd])
            elif op3 == 7:  # std
                assert addr % 8 == 0 and rd % 2 == 0
                store(addr, regs[rd])
                store(addr + 4, regs[rd + 1])
            else:
                raise SystemExit("mem op %x at %x" % (op3, pc))
        if val is not None and rd:
            regs[rd] = val
        regs[0] = 0
        pc, npc = (nxt, nxt + 4) if annul and op == 0 else (npc, nxt)
