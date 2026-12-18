# SPDX-License-Identifier: MIT
"""@package shave
@brief Runs single functions on SHAVE 0 from Python through the SPI monitor
(the step before shaves.py; used by shavetest.py).
"""

import time

from myr import ChipError
from shaves import words

SHAVE0, SHAVE_CLOCKS, CPR = 0x20F00000, 0x20FC0000, 0x10F00000


class Shave0:
    """SHAVE 0 with code at CODE, a stop stub at HALT and data at DATA."""

    CODE, HALT, DATA, STACK = 0x70000000, 0x70001000, 0x70002000, 0x7000FFF0

    def __init__(self, chip, code, halt):
        """@brief Power up SHAVE 0 and load @p code and the stop stub @p halt."""
        self.chip = chip
        poke = chip.poke
        peek = chip.peek
        poke(CPR + 8, 0xA005804E)  # clocks, including bit 15 for the SHAVE group
        poke(CPR + 0xC, 0xC0)
        poke(SHAVE_CLOCKS + 0x54, 0xFFFFF001)  # clocks of the group and of SHAVE 0
        r = peek(SHAVE_CLOCKS + 0x50)
        poke(SHAVE_CLOCKS + 0x50, r & ~1)  # reset pulse, then release
        poke(SHAVE_CLOCKS + 0x50, 0xFFFFFFFF)
        poke(SHAVE0 + 0x1000, 0x804)
        poke(SHAVE0, 0xFFFFFFEA)
        poke(SHAVE0 + 0x1058, 0x2AA)
        poke(SHAVE0, 0xFFFFFFD7)
        poke(SHAVE0 + 0x24, 0)
        poke(SHAVE0 + 0x7000, 0)
        poke(SHAVE0 + 0x20, 0)
        self.load(code)
        self.chip.write(self.HALT, words(halt))

    def load(self, code):
        """@brief Load new code."""
        self.chip.write(self.CODE, words(code) + [0] * 8)
        self.chip.poke(SHAVE0 + 0x6000, 0x20)

    def call(self, arg, timeout=1.0, stop=None):
        """@brief Run the code with argument @p arg (i18) and return i18 afterwards.

        @param arg     argument, put into i18
        @param timeout seconds to wait for the stop
        @param stop    address block (16 bytes) where the code is expected to stop; default HALT
        """
        poke = self.chip.poke
        poke(SHAVE0 + 0x1000, 0x804)
        poke(SHAVE0 + 0x11CC, self.STACK)
        poke(SHAVE0 + 0x11F8, self.HALT)
        poke(SHAVE0 + 0x11C8, arg)
        poke(SHAVE0 + 0x1010, 0xFFFFFFFF)
        poke(SHAVE0 + 0x1024, self.CODE)
        poke(SHAVE0 + 0x1000, 0x800)
        end = time.time() + timeout
        while self.chip.peek(SHAVE0 + 0x100C) != 0x3F000 or self.chip.peek(
            SHAVE0 + 0x1024
        ) & ~15 != (self.HALT if stop is None else stop):
            if time.time() > end:
                raise ChipError(
                    "SHAVE did not stop: reason %08x pc %08x"
                    % (self.chip.peek(SHAVE0 + 0x100C), self.chip.peek(SHAVE0 + 0x1024))
                )
        return self.chip.peek(SHAVE0 + 0x11C8)
