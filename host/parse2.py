# SPDX-License-Identifier: MIT
"""@package parse2
@brief Lists the records of a boot stream: labels, register writes, loads,
calls and the start address, with the first code words where it jumps to.

Usage: parse2.py FILE.mvcmd
"""

import collections
import struct
import sys

data = open(sys.argv[1], "rb").read()
pos = 4
counts = collections.Counter()
events = []
loads = []  # (address, offset in file, bytes)
while pos < len(data):
    opcode = data[pos]
    if opcode == 0:
        pos += 1
        counts["pad"] += 1
        continue
    if opcode == 0xA8:
        length = int.from_bytes(data[pos + 1 : pos + 4], "little")
        events.append(
            (pos, "LABEL", data[pos + 4 : pos + 3 + length].split(b"\0")[0].decode("latin1"))
        )
        pos += 3 + length
    elif opcode == 0x9A:
        addr, val = struct.unpack_from("<II", data, pos + 1)
        events.append((pos, "W32", hex(addr), hex(val)))
        pos += 9
    elif opcode == 0x8A:
        addr, count = struct.unpack_from("<IH", data, pos + 1)
        loads.append((addr, pos + 7, count * 4))
        pos += 7 + count * 4
    elif opcode == 0xBA:
        events.append((pos, "CALL_INIT", hex(struct.unpack_from("<I", data, pos + 1)[0])))
        pos += 5
    elif opcode == 0xA4:
        entry = struct.unpack_from("<I", data, pos + 1)[0]
        events.append((pos, "EXEC", hex(entry), data[pos + 5]))
        pos += 6
    else:
        print("UNKNOWN opcode", hex(opcode), "at", pos, "of", len(data), data[pos : pos + 16].hex())
        break
    counts[hex(opcode)] += 1
print("magic", data[:4], "size", len(data), "parsed to", pos, dict(counts))
print("events", len(events))
for e in events[:14]:
    print(e)
print("...")
for e in events[-12:]:
    print(e)
regions = collections.Counter()
for addr, _, length in loads:
    regions[hex(addr >> 24 << 24)] += length
print("load regions", dict(regions))
print("tail", data[-32:].hex())
for e in events:
    if e[1] in ("EXEC", "CALL_INIT"):
        target = int(e[2], 16)
        for addr, offset, length in loads:
            if addr <= target < addr + length:
                code = struct.unpack_from("<6I", data, offset + target - addr)
                print(e[1], e[2], "code LE words", [hex(v) for v in code])
                break
