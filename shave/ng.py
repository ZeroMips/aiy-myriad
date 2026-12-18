# SPDX-License-Identifier: MIT
"""@package ng
@brief First-day check, continued: how many byte sequences (n-grams) of
the compiled test function also occur in Google's firmware, for ma2450,
3720xx and shuffled bytes as a control.

Run from the repository root, like chk.py.
"""

import random

from chk import GOOGLE, sections


def code(name):
    return [b for sec, b in sections("shave/work/" + name)[2] if "text" in sec]


ma2450 = code("test_ma2450.ma2450.o")
other = code("test_3720xx.3720xx.o")
random.seed(1)
shuffled = [bytes(random.sample(list(b), len(b))) for b in ma2450]
for n in (4, 5, 6, 7, 8):
    google = {GOOGLE[i : i + n] for i in range(len(GOOGLE) - n)}

    def grams(blocks):
        return {b[i : i + n] for b in blocks for i in range(len(b) - n + 1)}

    a, b, r = grams(ma2450), grams(other), grams(shuffled)
    print(
        "len",
        n,
        "| ma2450 %d/%d" % (len(a & google), len(a)),
        "| only ma2450 %d/%d" % (len((a - b) & google), len(a - b)),
        "| only 3720xx %d/%d" % (len((b - a) & google), len(b - a)),
        "| shuffled %d/%d" % (len(r & google), len(r)),
        "|",
        [x.hex() for x in sorted(a & google)][:4] if n > 6 else "",
    )
