# SPDX-License-Identifier: MIT
"""@package codes
@brief Reads a number out of a probe by timing (before we had SPI).

The probe resets the chip after a delay that depends on the number found;
for each probe the wait before sending Google's firmware is raised until
the reset has happened, which tells the number.

Usage: codes.py NAME[:FIRST_WAIT]..
"""

import sys

from myrlab import setup, trial

## (wait in seconds, code it corresponds to)
WAITS = [(3, "crash/too early"), (10, 1), (20, 3), (31, 5), (42, 7), (54, 9)]

setup()
for arg in sys.argv[1:]:
    name, _, first = arg.partition(":")
    first = float(first or 0)
    result = "no reset within 54 s"
    for wait, code in WAITS:
        if wait < first:
            continue
        if trial("%s wait %d" % (name, wait), "probe_%s.mvcmd" % name, wait):
            result = "code %s" % code
            break
    print("RESULT", name, result, flush=True)
