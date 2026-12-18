# SPDX-License-Identifier: MIT
"""@package shaves
@brief All 12 SHAVEs through the SPI monitor.

Program images come from host/mkprog.py (linked for each slice). SHAVE n
owns the CMX slice at 0x70000000 + n * 128 KiB: code at +0x10, data from
+0x8000, stack below +0x1FFF0; returning lands on the stop stub at +0.
"""

import pickle
import struct

from myr import ChipError

SHAVE_CLOCKS, CPR = 0x20FC0000, 0x10F00000


def words(data):
    """@brief Bytes -> little-endian 32-bit words (zero padded)."""
    data = bytes(data) + bytes(-len(data) % 4)
    return list(struct.unpack("<%dI" % (len(data) // 4), data))


class Shaves:
    """The SHAVE group: power-up, loading and running."""

    @staticmethod
    def reg(i):
        """@brief Register block of SHAVE @p i."""
        return 0x20F00000 + 0x10000 * i

    @staticmethod
    def base(i):
        """@brief CMX slice of SHAVE @p i."""
        return 0x70000000 + 0x20000 * i

    @staticmethod
    def data(i):
        """@brief Data area in the slice of SHAVE @p i."""
        return 0x70008000 + 0x20000 * i

    def __init__(self, chip, count=12):
        """@brief Clocks on, reset released, SHAVEs 0..count-1 halted and reset, caches off."""
        self.chip = chip
        self.count = count
        self.entry = {}
        cmds = [
            ("w", CPR + 8, 0xA005804E),  # clocks, including bit 15 for the SHAVE group
            ("w", CPR + 0xC, 0xC0),
            ("w", SHAVE_CLOCKS + 0x54, 0xFFFFFFFF),  # all SHAVE clocks
            ("w", SHAVE_CLOCKS + 0x50, 0xFFFFF000),  # reset pulse
            ("w", SHAVE_CLOCKS + 0x50, 0xFFFFFFFF),
        ]
        for i in range(count):
            r = self.reg(i)
            cmds += [
                ("w", r + 0x1000, 0x804),  # halt
                ("w", r, 0xFFFFFFEA),  # core reset sequence
                ("w", r + 0x1058, 0x2AA),
                ("w", r, 0xFFFFFFD7),
                ("w", r + 0x24, 0),  # caches bypassed, windows unused
                ("w", r + 0x7000, 0),
                ("w", r + 0x20, 0),
            ]
        chip.script(cmds)

    def load(self, i, entry, image):
        """@brief Load a program image into the slice of SHAVE @p i."""
        self.chip.write(self.base(i), words(image) + [0] * 8)
        self.entry[i] = entry
        self.chip.poke(self.reg(i) + 0x6000, 0x20)

    def run(self, args, pre=(), post=(), loops=3000000, timeout=10.0):
        """@brief Start SHAVEs, wait for all of them, read their results.

        @param args {shave: argument (i18)}
        @param pre  commands to run before the start (e.g. writing jobs)
        @param post commands to run after the stop (e.g. reading results)
        @param loops   loop limit of each wait on the chip
        @param timeout seconds for the whole command list
        @return ({shave: i18 after the stop}, values read by @p post)
        """
        cmds = list(pre)
        starts = []
        for i, arg in args.items():
            r = self.reg(i)
            cmds += [
                ("w", r + 0x1000, 0x804),
                ("w", r + 0x11CC, self.base(i) + 0x1FFF0),  # i19 stack
                ("w", r + 0x11F8, self.base(i)),  # i30 return to the stop stub
                ("w", r + 0x11C8, arg),  # i18 argument
                ("w", r + 0x1010, 0xFFFFFFFF),  # clear status
                ("w", r + 0x1024, self.entry[i]),  # program counter
            ]
            starts.append(("w", r + 0x1000, 0x800))
        cmds += starts
        cmds += [("=", self.reg(i) + 0x100C, 0x3F000) for i in args]  # stopped
        cmds += [("r", self.reg(i) + 0x11C8) for i in args]
        cmds += [("r", self.reg(i) + 0x1024) for i in args]
        cmds += list(post)
        values = self.chip.script(cmds, loops, timeout)
        k = len(args)
        for i, pc in zip(args, values[k : 2 * k]):
            if pc & ~15 != self.base(i):
                raise ChipError("SHAVE %d stopped at %08x" % (i, pc))
        return dict(zip(args, values[:k])), values[2 * k :]


def unpack(path):
    """@brief Read a .prog file: [(entry, image)] for every slice."""
    return pickle.load(open(path, "rb"))
