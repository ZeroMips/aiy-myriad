# SPDX-License-Identifier: MIT
"""@package dec
@brief Decodes recordings of the pulse wire: edges -> words -> frames.

Used by the first experiments (leon/dump1.c, kit/rx.c). A 0 bit is a short
low pulse, a 1 bit a long one; a long high gap ends a word. Pulse lengths
are measured against the shortest pulses, so the absolute speed does not
matter.

Usage: dec.py FILE.edges  (lines "time level")
"""

import sys


def words(edges):
    """@brief Turn edges into words.

    @param edges list of (time, level)
    @return list of (bit count, value)
    """
    lows = [(b[0] - a[0]) for a, b in zip(edges, edges[1:]) if a[1] == 0]
    if not lows:
        return []
    unit = sorted(lows)[len(lows) // 10]
    out = []
    bits = []
    for a, b in zip(edges, edges[1:] + [(edges[-1][0] + 100 * unit, 1)]):
        length = (b[0] - a[0]) / unit
        if a[1] == 0:
            bits.append(1 if length > 2 else 0)
        elif length > 3:  # gap: end of word
            if bits:
                out.append((len(bits), int("".join(map(str, bits)), 2)))
            bits = []
    if bits:
        out.append((len(bits), int("".join(map(str, bits)), 2)))
    return out


def frames(ws):
    """@brief Find frames: 0xC0DE0000 | tag, count, words..., XOR of the words.

    @param ws output of words()
    @return list of (tag, words, ok)
    """
    i = 0
    out = []
    while i < len(ws):
        if ws[i][0] == 32 and ws[i][1] >> 16 == 0xC0DE and i + 1 < len(ws):
            n = ws[i + 1][1]
            body = ws[i + 2 : i + 2 + n]
            x = 0
            for _, w in body:
                x ^= w
            ok = (
                n < 64
                and len(body) == n
                and all(k == 32 for k, _ in body)
                and i + 2 + n < len(ws)
                and ws[i + 2 + n][1] == x
            )
            out.append((ws[i][1] & 0xFFFF, [w for _, w in body], ok))
            i += 3 + n if ok else 1
        else:
            i += 1
    return out


## Register names of the frames, see leon/dump1.c and leon/spidump.c.
SYS = "clk0 clk1 rst0 rst1 chipid iso pwrA pwrB pwrstat shvclk shvrst".split()
SHV = (
    "rstreg L2part winctl ctrl status x100c irqstat x1018 x1020 pc halt x1804 "
    "i18 i19 i30 i9 i10 x6010 l1ctl"
).split()
SPI = (
    "rxlvl0 sr0 CTRLR0 CTRLR1 SSIENR TXFTLR RXFTLR TXFLR RXFLR SR IMR RISR DMACR IDR VERSION "
    "pin16 pin17 pin18 pin19 cpr114 clk1"
).split()
## Frame tag -> (title, register names).
NAMES = {
    9: ("SPI after boot", SPI),
    1: ("system before", SYS),
    2: ("system after power-up", SYS),
    3: ("SHAVE before start", SHV),
    4: ("code in memory", ["code%d" % i for i in range(6)] + ["halt0", "halt1"]),
    5: ("SHAVE right after start", SHV),
    6: ("SHAVE a bit later", SHV),
    7: ("SHAVE after halt request", SHV),
}


def report(edges):
    """@brief Print the frames of a recording as register tables.

    @return the frames
    """
    found = frames(words(edges))
    print("edges", len(edges), "frames", [(tag, "ok" if ok else "BAD") for tag, _, ok in found])
    table = {}
    for tag, ws, ok in found:
        _, names = NAMES.get(tag, (str(tag), []))
        table[tag] = dict(zip(names, ws)) if ok else {}
    for group in ((1, 2), (3, 5, 6, 7), (4,), (9,)):
        group = [tag for tag in group if table.get(tag)]
        if not group:
            continue
        print("  %-9s" % "" + " ".join("%-24s" % NAMES[tag][0] for tag in group))
        for name in NAMES[group[0]][1]:
            print(
                "  %-9s" % name + " ".join("%-24s" % ("%08x" % table[tag][name]) for tag in group)
            )
    return found


def read_edges(path):
    """@brief Read a recording of kit/rx.c."""
    return [tuple(map(int, line.split())) for line in open(path) if line[0].isdigit()]


if __name__ == "__main__":
    report(read_edges(sys.argv[1]))
