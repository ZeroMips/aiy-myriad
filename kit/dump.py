# SPDX-License-Identifier: MIT
"""@package dump
@brief Sends a boot stream and records the pulses on the ready wire with rx
(kit/rx.c), into NAME.RUN.edges (decoded by host/dec.py).

Usage: dump.py NAME [RUNS]
"""

import atexit
import subprocess
import sys
import time

from myrlab import reset, send, setup, write_file

setup()
name = sys.argv[1]
# no 50 ms real-time pauses while recording; restored at exit
RT_RUNTIME = "/proc/sys/kernel/sched_rt_runtime_us"
old = open(RT_RUNTIME).read().strip()
atexit.register(lambda: write_file(RT_RUNTIME, old))
write_file(RT_RUNTIME, -1)
for run in range(int(sys.argv[2]) if len(sys.argv) > 2 else 1):
    reset()
    rx = subprocess.Popen(["./rx", "14"], stdout=open("%s.%d.edges" % (name, run), "w"))
    time.sleep(0.3)
    send("probe_%s.mvcmd" % name)
    rx.wait()
    print(name, run, "recorded", flush=True)
