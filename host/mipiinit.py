# SPDX-License-Identifier: MIT
"""@package mipiinit
@brief Prints the register writes of Google's DrvMipiInit (0x80404500) for a
MIPI configuration, by running it in host/lemu.py.

The configuration struct is filled like Google's passthrough driver does
(bonnet/drivers/passthrough/passthrough.cc, 0x8006a760 and 0x8006a83c):
+0x00 controller, +0x04 1, +0x08 direction (0 receive, 1 transmit), +0x0c
lanes, +0x10 lane rate in Mbit/s, +0x14 virtual channel, +0x18 data type,
+0x54 width, +0x58 height + 2; the transmitter also has a second stream.

Usage: mipiinit.py [rx|tx] [RATE] [WIDTH HEIGHT]
The transmitter's PLL lock (0x30C00260 bit 2 for controller 3) is reported
as set.
"""

import sys

from lemu import Emulator, put_struct

## DrvMipiInit in Google's firmware.
DRV_MIPI_INIT = 0x80404500
## Where the configuration struct is put in emulator memory.
CFG = 0x9E000000


def config(direction, rate, width, height):
    """@brief The configuration words as Google's passthrough driver fills them."""
    w = [0] * 32
    w[0] = 3 if direction else 0
    w[1] = 1
    w[2] = direction
    w[3] = 2  # lanes
    w[4] = rate
    w[5] = 0  # virtual channel
    w[6] = 0x2B  # RAW10
    if direction:
        w[7], w[8], w[9], w[10], w[11], w[12] = height, 0x10, 0, 0x12, 1, 0x10
        w[0x5C // 4] = 0x2EE0
    w[0x54 // 4] = width
    w[0x58 // 4] = height + 2
    return w


def main():
    """@brief Run DrvMipiInit for the command line's configuration, print its accesses."""
    direction = 1 if len(sys.argv) > 1 and sys.argv[1] == "tx" else 0
    rate = int(sys.argv[2]) if len(sys.argv) > 2 else 912
    width, height = (int(sys.argv[3]), int(sys.argv[4])) if len(sys.argv) > 4 else (1640, 1232)
    emu = Emulator(hw={0x30C00260: 0x24})
    put_struct(emu, CFG, config(direction, rate, width, height))
    result = emu.call(DRV_MIPI_INIT, [CFG])
    print("DrvMipiInit returned %d after %d steps" % (result, emu.steps))
    for kind, addr, value, pc in emu.log:
        print("%s %08x %08x  (pc %08x)" % (kind, addr, value, pc))


if __name__ == "__main__":
    main()
