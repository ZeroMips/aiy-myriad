# SPDX-License-Identifier: MIT
"""@package emu
@brief Runs the real SPARC words of leon/shave1.c against a mock chip and
checks the result code the program reports.

shave1.c reports by waiting code << 25 delay loops before a chip reset.
The emulator runs delay loops in one step and measures the longest one.
Only the instructions that program uses are implemented (condition codes:
zero, negative, carry).
"""

## Delay loop turns per result code unit.
UNIT = 1 << 25
## Load address of the LEON program.
BASE = 0x70180000
## SHAVE 0 registers.
SHAVE0 = 0x20F00000


def run(words, mode, shave_fn):
    """@brief Emulate until the chip resets itself.

    @param words    LEON instruction words, loaded at BASE
    @param mode     mock chip behaviour: "nopower" (island never on),
                    "hang" (SHAVE never stops), "reason0" (stops for
                    another reason), anything else: normal
    @param shave_fn the SHAVE function: result = shave_fn(argument)
    @return ("reset" or "loop", longest delay loop)
    """
    regs = [0] * 32
    windows = []
    mem = {0x20EF0020: 0x7FF8, 0x20EF0024: 0xF8007, 0x20EF0028: 0xF8007, 0x20EF002C: 0xFF6F8007}
    pc, npc = BASE, BASE + 4
    zero = 0
    carry = negative = False
    longest = 0
    steps = 0

    def load(addr):
        return mem.get(addr, 0)

    def store(addr, val):
        mem[addr] = val
        if addr == 0x20EF0024 and val & 8 and mode != "nopower":
            mem[0x20EF002C] |= 8  # power island reports "on"
        if addr == SHAVE0 + 0x1000 and val == 0x800 and mode != "hang":  # SHAVE started
            mem[SHAVE0 + 0x11C8] = shave_fn(mem[SHAVE0 + 0x11C8])
            mem[SHAVE0 + 0x1004] = 1
            mem[SHAVE0 + 0x105C] = 0x1000 | ((0 if mode == "reason0" else 31) << 13)

    while True:
        steps += 1
        assert steps < 9e6, "emulation too long"
        w = words[(pc - BASE) // 4]
        nxt = npc + 4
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
            elif op2 == 2:  # branch
                cond = (w >> 25) & 15
                annul = (w >> 29) & 1
                disp = w & 0x3FFFFF
                disp = disp - 0x400000 if disp & 0x200000 else disp
                target = pc + 4 * disp
                take = {
                    8: 1,
                    9: not zero,
                    1: zero,
                    5: carry,
                    13: not carry,
                    6: negative,
                    14: not negative,
                }[
                    cond
                ]  # ba, bne, be, bcs, bcc, bneg, bpos
                if target == pc:
                    return "loop", longest
                if take:
                    nxt = target
                if annul and (cond == 8 or not take):
                    raise SystemExit("annul not supported")
            else:
                raise SystemExit("op2 %d" % op2)
        elif op == 1:  # call
            regs[15] = pc
            nxt = (pc + 4 * (w & 0x3FFFFFFF)) & 0xFFFFFFFF
        elif op == 2:
            if op3 == 0x3C:  # save
                val = (a + b) & 0xFFFFFFFF
                windows.append(regs[16:32])
                regs[24:32] = regs[8:16]
                regs[8:24] = [0] * 16
            elif op3 == 0x3D:  # restore
                val = (a + b) & 0xFFFFFFFF
                regs[8:16] = regs[24:32]
                regs[16:32] = windows.pop()
            elif op3 == 0x38:  # jmpl
                nxt = (a + b) & 0xFFFFFFFF
                val = pc
            else:
                kind = op3 & 15
                if op3 == 0x25:
                    val = (a << (b & 31)) & 0xFFFFFFFF
                elif op3 == 0x26:
                    val = a >> (b & 31)
                else:
                    val = {0: a + b, 1: a & b, 2: a | b, 3: a ^ b, 4: a - b, 5: a & ~b, 6: a | ~b}[
                        kind
                    ] & 0xFFFFFFFF
                if op3 & 16 and op3 < 0x20:  # sets condition codes
                    zero = val == 0
                    negative = bool(val >> 31)
                    carry = (a + b > 0xFFFFFFFF) if kind == 0 else (b > a) if kind == 4 else False
                    next_word = words[(npc - BASE) // 4]
                    if kind == 4 and b == 1 and next_word == 0x12BFFFFF:
                        # delay loop (subcc x, 1, x; bne -1): run it in one go
                        longest = max(longest, a)
                        val = 0
                        zero = True
        else:
            addr = (a + b) & 0xFFFFFFFF
            if op3 == 0:  # ld
                val = load(addr)
            elif op3 == 4:  # st
                if addr == 0x10F00020:
                    return "reset", longest
                store(addr, regs[rd])
            else:
                raise SystemExit("mem op")
        if val is not None and rd:
            regs[rd] = val
        regs[0] = 0
        pc, npc = npc, nxt


def result_code(words, mode, shave_fn):
    """@brief The code the program reports (its delay before the reset, in UNITs)."""
    end, longest = run(words, mode, shave_fn)
    assert end == "reset", end
    assert longest % UNIT == 0, hex(longest)
    return longest // UNIT


def check(name, words, cflags):
    """@brief Emulate a shave1.c build in all mock-chip modes and compare with the codes its options promise.

    @param name    variant name (for the message)
    @param words   LEON instruction words
    @param cflags the compiler options it was built with
    """
    opts = dict((d[2:].split("=") + ["1"])[:2] for d in cflags)
    want = int(opts.get("WANT", "0x58E5"), 0)
    arg = int(opts.get("ARG", "10"))

    def f1(n):
        return ((n * n * 7 + 3) ^ 0x5A5A) & 0xFFFFFFFF

    def wrong(n):
        return 0x777

    got = {
        mode: result_code(
            words, mode if mode not in ("good", "bad") else "x", wrong if mode == "bad" else f1
        )
        for mode in ("good", "bad", "reason0", "hang", "nopower")
    }
    ok = f1(arg) == want
    if "FORCE" in opts:
        expected = dict.fromkeys(got, int(opts["FORCE"]))
    elif "REASON" in opts:
        expected = dict(good=9, bad=9, reason0=3, hang=1, nopower=9)
    elif "DIAG2" in opts:
        expected = dict(good=7 if ok else 9, bad=9, reason0=7 if ok else 9, hang=3, nopower=9)
    elif "DIAG" in opts:
        expected = dict.fromkeys(got, 5)
        expected["nopower"] = 9
    else:
        expected = dict(good=1 if ok else 3, bad=3, reason0=5, hang=7, nopower=9)
    print("  emulated", name, got)
    assert got == expected, ("EXPECTED", expected)
