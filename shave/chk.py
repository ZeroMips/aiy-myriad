# SPDX-License-Identifier: MIT
"""@package chk
@brief First-day check: is the compiler's MA2450 code the same kind of code
as in Google's firmware?

Compares the code of small test objects compiled for ma2450 and for
3720xx (another Myriad) with Google's firmware: do the first bytes of a
function appear there, and how often would that happen by chance?

Run from the repository root; needs shave/work/{test,ret}_*.o from the
first experiments and private/myriad_fw.mvcmd.
"""

import struct


def sections(path):
    """@brief ELF machine, flags and [(name, bytes)] of the PROGBITS sections."""
    data = open(path, "rb").read()
    assert data[:4] == b"\x7fELF"
    (shoff,) = struct.unpack_from("<I", data, 32)
    count, strndx = struct.unpack_from("<HH", data, 48)
    headers = [struct.unpack_from("<10I", data, shoff + 40 * i) for i in range(count)]
    strtab = data[headers[strndx][4] : headers[strndx][4] + headers[strndx][5]]
    machine = struct.unpack_from("<H", data, 18)[0]
    flags = struct.unpack_from("<I", data, 36)[0]
    return (
        machine,
        flags,
        [
            (strtab[h[0] :].split(b"\0")[0].decode(), data[h[4] : h[4] + h[5]])
            for h in headers
            if h[1] == 1 and h[5]
        ],
    )


## Google's firmware.
GOOGLE = open("private/myriad_fw.mvcmd", "rb").read()

if __name__ == "__main__":
    for name in ("test_ma2450.ma2450.o", "ret.ma2450.o", "ret.3720xx.o", "test_3720xx.3720xx.o"):
        machine, flags, secs = sections("shave/work/" + name)
        print(name, "machine", machine, "flags", hex(flags))
        for sec, code in secs:
            if "text" in sec:
                print(
                    "  ",
                    sec,
                    len(code),
                    "bytes",
                    code[-32:].hex() if len(code) > 64 else code.hex(),
                )
    for name in ("ret.ma2450.o", "ret.3720xx.o"):
        for sec, code in sections("shave/work/" + name)[2]:
            if "text" in sec:
                for length in (len(code), 12, 8, 6, 5, 4):
                    if length <= len(code):
                        print(
                            name,
                            "first",
                            length,
                            "bytes",
                            code[:length].hex(),
                            "found in Google firmware:",
                            GOOGLE.count(code[:length]),
                            "x; chance level ~%.2g" % (len(GOOGLE) / 256**length),
                        )
