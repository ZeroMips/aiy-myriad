# SPDX-License-Identifier: MIT
"""@package txinit
@brief Prints the register writes of Google's camera passthrough output path
(memory -> LCD controller -> MIPI TX controller 3 -> Pi), by running the
functions Google's passthrough driver calls (bonnet/drivers/passthrough,
0x8006a83c, 0x8006aa4c, 0x8006a950, 0x8006af38) in host/lemu.py.

Usage: txinit.py [WIDTH HEIGHT [BUFFER [RATE]]]
"""

import sys

from lemu import Emulator, put_struct
from mipiinit import CFG, DRV_MIPI_INIT, config

LCD = 0x30FC0000


def main():
    """@brief Run Google's output path functions one by one, print their accesses."""
    width, height = (int(sys.argv[1]), int(sys.argv[2])) if len(sys.argv) > 2 else (1640, 1232)
    buf = int(sys.argv[3], 0) if len(sys.argv) > 3 else 0x83000000
    rate = int(sys.argv[4]) if len(sys.argv) > 4 else 912
    emu = Emulator(hw={0x30C00260: 0x24, 0x10F000F0: 0x00D80280})
    put_struct(emu, CFG, config(1, rate, width, height))
    steps = [
        ("aux clock bit 12, source 2, 1/1 (0x8006af70)", 0x80401788, [0x1000, 2, 1, 1]),
        ("aux clocks CIF0, LCD, source 6, 1/1", 0x80401788, [0x280, 6, 1, 1]),
        ("DrvMipiInit, TX controller 3", DRV_MIPI_INIT, [CFG]),
        ("route TX 3 (0x80404dec(3, 3))", 0x80404DEC, [3, 3]),
        (
            "LCD timing (0x80403de8)",
            0x80403DE8,
            [LCD, width, 0x28, 0x3E8, 0, height, 0x14, 0xA, 0xA],
        ),
        ("LCD output format (0x80403ed0)", 0x80403ED0, [LCD, width, height, 0, 0, 0x4009200]),
        ("LCD layer off (0x80403ef8)", 0x80403EF8, [LCD, 0, 0, 0, 0, 0, 0]),
        ("LCD +8 = 8", None, None),
        (
            "LCD layer: buffer (0x80403ef8)",
            0x80403EF8,
            [LCD, buf, width, height, 2, 2 * width, 0x601],
        ),
        ("LCD start (0x80403ea4)", 0x80403EA4, [LCD, 0, 0x40004, 0x8EC46]),
    ]
    for name, fn, args in steps:
        print("#", name)
        if fn is None:
            print("w %08x %08x" % (LCD + 8, 8))
            continue
        emu.log.clear()
        emu.calls.clear()
        result = emu.call(fn, args)
        others = sorted({"%x" % t for _, t in emu.calls})
        print(
            "#   returned %d after %d steps%s"
            % (result, emu.steps, ", calls " + " ".join(others) if others else "")
        )
        for kind, addr, value, pc in emu.log:
            print("%s %08x %08x  (pc %08x)" % (kind, addr, value, pc))


if __name__ == "__main__":
    main()
