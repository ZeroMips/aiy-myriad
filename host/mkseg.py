# SPDX-License-Identifier: MIT
"""@package mkseg
@brief Google's boot stream private/myriad_fw.mvcmd -> private/seg.pkl.

seg.pkl is a list of (address, bytes, section label) of everything the
stream loads, for sdis.py and syms.py. See mkprobe.py for the stream format.

Usage: mkseg.py [OUT]
"""

import pickle
import struct
import sys

data = open("private/myriad_fw.mvcmd", "rb").read()
pos = 4  # after the magic
label = ""
segments = []
while pos < len(data):
    opcode = data[pos]
    if opcode == 0:  # padding
        pos += 1
    elif opcode == 0xA8:  # label
        length = int.from_bytes(data[pos + 1 : pos + 4], "little")
        label = data[pos + 4 : pos + 3 + length].split(b"\0")[0].decode("latin1")
        pos += 3 + length
    elif opcode == 0x9A:  # register write
        pos += 9
    elif opcode == 0x8A:  # load
        addr, count = struct.unpack_from("<IH", data, pos + 1)
        segments.append((addr, data[pos + 7 : pos + 7 + 4 * count], label))
        pos += 7 + 4 * count
    elif opcode == 0xBA:  # call while loading
        pos += 5
    elif opcode == 0xA4:  # execute
        pos += 6
    else:
        sys.exit("unknown opcode at %d" % pos)
pickle.dump(segments, open(sys.argv[1] if len(sys.argv) > 1 else "private/seg.pkl", "wb"))
print(len(segments), "segments")
