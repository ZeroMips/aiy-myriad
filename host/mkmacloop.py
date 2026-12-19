# SPDX-License-Identifier: MIT
"""@package mkmacloop
@brief Writes shave/src/macloop.h: the convolution's multiply-accumulate loop
for 4 output places as one inline-assembly statement (MAC_LOOP(n): n pairs of
input planes), software-pipelined.

One loop iteration is one pair of planes. The vector unit runs the 4 blocks of
macblock.h back to back (24 cycles each: partial sum, 16 products, 7 cycles
gap); the loads of the next iteration (16 weight vectors, 2 input vectors per
place) go into free load-unit slots, each between the last use of its register
in this iteration and 7 cycles before its first use in the next one. If they do
not fit, the last gap grows by the fewest cycles that make them fit. Pointer
increments and the loop branch (6 delay slots) go into free integer/branch
slots.

Registers: v0..v15 weights, v16+2j / v17+2j inputs of place j (planes A, B),
clobbered; the schedule's i1..i4 (input pointers plane A of places 0..3),
i5..i8 (plane B), i9 (weights) and i10 (counter) become the operands x0..x3,
y0..y3, wp and cnt; a0..a3 partial sums, p2 bytes per pair of planes, one.

Usage: mkmacloop.py   (writes shave/src/macloop.h, prints the schedule summary)
"""

import os
import re

LAT = 7  # cycles from a load to the first use of its register
BLOCK = 24  # cycles per place: 17 instructions + 7 gap
PLACES = 4


def vau_ops():
    """@brief {position: VAU instruction text} of one iteration (gap of the last block excluded)."""
    ops = {}
    for j in range(PLACES):
        b = BLOCK * j
        a, xa, xb = "%%[a%d]" % j, "v%d" % (16 + 2 * j), "v%d" % (17 + 2 * j)
        ops[b] = ("VAU.MACPZ.f16 %s %%[one]" % a, None)
        for k in range(16):
            x, w, lane = (xa if k < 8 else xb), "v%d" % k, k % 8
            if k < 2:
                op = "VAU.MACPZ.f16 %s %s" % (x, w)
            elif k < 15:
                op = "VAU.MACP.f16 %s %s" % (x, w)
            else:
                op = "VAU.MACPW.f16 %s %s %s" % (a, x, w)
            ops[b + 1 + k] = (op, lane)
    return ops


def loads(period):
    """@brief Next-iteration loads: (register, pointer, offset, earliest, latest) per half."""
    out = []
    for j in range(PLACES):
        b = BLOCK * j
        for reg, ptr, last, first in (
            (16 + 2 * j, "i%d" % (1 + j), b + 8, b + 1),
            (17 + 2 * j, "i%d" % (5 + j), b + 16, b + 9),
        ):
            for half, off in (("L", 0), ("H", 8)):
                out.append((reg, half, ptr, off, last + 1, period + first - LAT))
    b = BLOCK * (PLACES - 1)
    for i in range(16):
        for half, off in (("L", 0), ("H", 8)):
            out.append((i, half, "i9", 16 * i + off, b + 2 + i, period + 1 + i - LAT))
    return out


def schedule(extra):
    """@brief Place everything for a last gap of 7 + @p extra cycles; None if it does not fit."""
    period = BLOCK * PLACES + extra
    vau = vau_ops()
    lsu = {p: [] for p in range(period)}  # free units per position
    for p in range(period):
        busy0 = p in vau and vau[p][1] is not None
        lsu[p] = ["LSU1"] if busy0 else ["LSU0", "LSU1"]
    # integer work first: pointer increments right at the start, counter, branch
    iau = {}
    for k in range(8):
        iau[k] = "IAU.ADD i%d i%d %%[p2]" % (1 + k, 1 + k)
    iau[8] = "IAU.INCS i9 256"
    iau[9] = "IAU.INCS i10 -1"
    branch = period - 7  # 6 delay slots fill the end of the body
    cmu = {branch - 1: "CMU.CMZ.i32 i10"}  # right before: other units may change the flags
    placed = {}
    todo = sorted(loads(period), key=lambda x: x[5])  # earliest deadline first
    for reg, half, ptr, off, early, late in todo:
        early = max(early, 9)  # after the pointer increments
        late = min(late, period - 1)
        for p in range(early, late + 1):
            if lsu[p]:
                unit = lsu[p].pop(0)
                placed.setdefault(p, []).append(
                    "%s.LDO.64.%s v%d %s %d" % (unit, half, reg, ptr, off)
                )
                break
        else:
            return None
    body = []
    for p in range(period):
        parts = []
        if p in vau:
            op, lane = vau[p]
            if lane is not None:
                parts.append("LSU0.SWZV8 [%s]" % (str(lane) * 8))
            parts.append(op)
        parts += placed.get(p, [])
        if p in iau:
            parts.append(iau[p])
        if p in cmu:
            parts.append(cmu[p])
        if p == branch:
            parts += ["PEU.PC1C NEQ", "BRU.BRA .Lmacloop%="]
        body.append(" || ".join(parts) if parts else "NOP")
    return period, body


def prologue():
    """@brief The first pair's loads and the wait for them (pointers come set up from C)."""
    lines = []
    for i in range(16):
        lines.append(
            "LSU0.LDO.64.L v%d i9 %d || LSU1.LDO.64.H v%d i9 %d" % (i, 16 * i, i, 16 * i + 8)
        )
    for j in range(PLACES):
        for reg, ptr in ((16 + 2 * j, 1 + j), (17 + 2 * j, 5 + j)):
            lines.append(
                "LSU0.LDO.64.L v%d i%d 0 || LSU1.LDO.64.H v%d i%d 8" % (reg, ptr, reg, ptr)
            )
    # the body steps every pointer to the next pair before its first load
    lines.append("NOP %d" % LAT)
    return lines


# Integer registers of the schedule -> asm operands: the compiler ignores
# integer-register clobbers and keeps its own values there.
OPERANDS = dict(
    [("i%d" % (1 + j), "%%[x%d]" % j) for j in range(4)]
    + [("i%d" % (5 + j), "%%[y%d]" % j) for j in range(4)]
    + [("i9", "%[wp]"), ("i10", "%[cnt]")]
)


def operands(line):
    """@brief @p line with the schedule's integer registers replaced by asm operands."""
    return re.sub(r"(?<![.\w])i\d+\b", lambda m: OPERANDS[m.group(0)], line)


def literal(line):
    """@brief A bundle as one or two string literals of the macro (split at a || if it is long)."""
    if len(line) <= 70 or " || " not in line:
        return '\t"%s\\n\\t"\t\\\n' % line
    cut = min(
        (m.start() for m in re.finditer(r" \|\| ", line)), key=lambda i: abs(i - len(line) // 2)
    )
    return '\t"%s ||"\t\\\n\t"%s\\n\\t"\t\\\n' % (line[:cut], line[cut + 3 :])


def wrap(items, per_line=7):
    """@brief Comma separated @p items over several lines of the macro."""
    rows = [", ".join(items[i : i + per_line]) for i in range(0, len(items), per_line)]
    return (",\t\\\n\t  ").join(rows)


def main():
    for extra in range(0, 40):
        result = schedule(extra)
        if result:
            break
    period, body = result
    lines = prologue() + [".Lmacloop%=:"] + body + ["NOP 7"]
    text = "".join(literal(operands(line)) for line in lines)
    clob = wrap(['"v%d"' % i for i in range(24)])
    header = """// SPDX-License-Identifier: MIT
/**
 * @file macloop.h
 * @brief Generated by host/mkmacloop.py: the convolution's multiply-accumulate
 *        loop for 4 output places, %d cycles per pair of input planes
 *        (last gap 7 + %d cycles).
 *
 * MAC_LOOP(pairs) runs pairs >= 1 pairs of planes. Expects in scope: half8 a0..a3
 * (partial sums, updated), const half8 *q (input of place 0, plane A),
 * int s (stride in vectors), int plane (plane size in vectors),
 * const half8 *w (weights of the first pair), half8 one (all lanes 1).
 * The loads of the last iteration read one step beyond the data (unused).
 */

#define MAC_LOOP(pairs)							\\
do {									\\
	const half8 *x0 = q, *x1 = q + s, *x2 = q + 2 * s, *x3 = q + 3 * s;	\\
	const half8 *y0 = x0 + plane, *y1 = x1 + plane;			\\
	const half8 *y2 = x2 + plane, *y3 = x3 + plane, *wp = w;	\\
	int cnt = (pairs);						\\
									\\
	__asm__ volatile(						\\
%s	: [a0] "+r"(a0), [a1] "+r"(a1), [a2] "+r"(a2), [a3] "+r"(a3),	\\
	  [x0] "+r"(x0), [x1] "+r"(x1), [x2] "+r"(x2), [x3] "+r"(x3),	\\
	  [y0] "+r"(y0), [y1] "+r"(y1), [y2] "+r"(y2), [y3] "+r"(y3),	\\
	  [wp] "+r"(wp), [cnt] "+r"(cnt)				\\
	: [p2] "r"(32 * plane), [one] "r"(one)				\\
	: "memory",							\\
	  %s);							\\
} while (0)
""" % (
        period,
        period - BLOCK * PLACES,
        text,
        clob,
    )
    path = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "shave", "src", "macloop.h"
    )
    open(path, "w").write(header)
    print(
        "macloop.h: %d cycles per pair (%d extra), %d bundles" % (period, period - 96, len(lines))
    )


main()
