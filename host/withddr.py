# SPDX-License-Identifier: MIT
"""@package withddr
@brief Puts Google's DDR start-up program in front of our boot streams.

Usage: withddr.py NAME.. : build/probe_NAME.mvcmd -> build/probe_NAMEd.mvcmd

Google's stream runs its DDR set-up while loading (record 0xba at offset
22048). We keep everything before its main program (the label
"main.stripped") and append our stream. Google's file is private
(tools/get-firmware.sh copies it from the kit).
"""

import sys

google = open("private/myriad_fw.mvcmd", "rb").read()
## Offset of the label "main.stripped": everything before it is DDR start-up.
CUT = 32296
assert (
    google[22048] == 0xBA
    and google[CUT : CUT + 1] == b"\xa8"
    and b"main.stripped" in google[CUT : CUT + 24]
)
for name in sys.argv[1:]:
    ours = open("build/probe_%s.mvcmd" % name, "rb").read()
    assert ours[:4] == google[:4]
    out = google[:CUT] + bytes(4) + ours[4:]
    assert (CUT + 4) % 8 == 4  # keeps the alignment of our part
    open("build/probe_%sd.mvcmd" % name, "wb").write(out)
    print(name, len(out), "bytes")
