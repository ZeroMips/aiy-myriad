# SPDX-License-Identifier: MIT
"""@package blocks
@brief Issue slots per basic block of functions in a SHAVE assembly file
(no stalls counted), to see where the cycles of a kernel go.

Usage: blocks.py FILE.s FUNCTION..   (e.g. shave/work/yolo.s .text.conv_cell4)
"""

import re
import sys

source = open(sys.argv[1]).read()
for fn in sys.argv[2:]:
    start = re.search(r"\n\s*(\.L)?%s:" % fn, source).start()
    end = source.find(".size", start)
    body = source[start + 1 : end if end > 0 else None]
    block = "entry"
    slots = {}
    for line in body.split("\n")[1:]:
        text = line.strip()
        m = re.match(r"(\.LBB\w+):", text)
        if m:
            block = m.group(1)
            continue
        if (
            not text
            or text.startswith(("//", ".", "||"))
            or text.split("//")[0].strip().endswith(":")
        ):
            continue  # comments, directives, parallel parts of one instruction, labels
        m = re.match(r"NOP (\d+)", text)
        slots[block] = slots.get(block, 0) + (int(m.group(1)) if m else 1)
    print(fn, slots)
