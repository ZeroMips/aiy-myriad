# SPDX-License-Identifier: MIT
"""@package t_cam3
@brief Camera input, step 3: Google's sequence for the SIPP clock domain
(which holds the MIPI blocks), then read MIPI and SIPP registers.

CPR enable sets 0x10F00008 |= 0x6001000E, 0x10F0000C |= 0x40; MSS clocks
0x30F10044 (enable), 0x30F10040 (resets, 1 = released); SIPP domain clocks
0x30C10044 (enable), 0x30C1003C (state), resets 0x30C10040.
"""

from myr import Chip, ChipError

MIPI = 0x30C00000


def nonzero(chip, base, n):
    """@brief The non-zero words of @p n words from @p base, as text (or the error)."""
    try:
        v = chip.read(base, n)
    except ChipError as e:
        return "read failed: %s" % e
    found = ["%03x:%08x" % (4 * i, x) for i, x in enumerate(v) if x]
    return "%d nonzero: %s" % (len(found), " ".join(found[:48]))


def show(chip, title):
    """@brief Print the clock, reset and MIPI registers under @p title."""
    print("==", title, flush=True)
    for name, base, n in (
        ("MSS CPR ", 0x30F10030, 8),
        ("SIPP CPR", 0x30C10030, 8),
        ("MIPI    ", MIPI, 256),
        ("MIPI+400", MIPI + 0x400, 256),
        ("SIPP ctl", 0x30C40000, 32),
        ("IBUF    ", 0x30C20000, 16),
    ):
        print("  ", name, nonzero(chip, base, n), flush=True)


chip = Chip(6000000)
show(chip, "as booted")
chip.script(
    [
        ("w", 0x10F00008, 0x6001000E),
        ("w", 0x10F0000C, 0x40),
        ("w", 0x30F10044, 0xFFFFFFFF),
        ("w", 0x30F10040, 0xFFFFFFFF),
    ]
)
show(chip, "MSS clocks on, resets released")
chip.script([("w", 0x30C10044, 0xFFFFFFFF), ("w", 0x30C10040, 0xFFFFFFFF)])
show(chip, "SIPP domain clocks on, resets released")
