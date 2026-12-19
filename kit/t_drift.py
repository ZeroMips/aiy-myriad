# SPDX-License-Identifier: MIT
"""@package t_drift
@brief Sustained-load drift test: does the firmware thermal-manage this workload?

Runs the whole network repeatedly for N minutes, aggregates per-minute p50, p95
and throughput, and reports the duty-cycle signature: p95 separating from a flat
p50 (about half the runs slowed, interleaved) together with a throughput step.
On the USB sticks this engaged at about 10 minutes of full-utilization load
(median flat at 9.98 ms, p95 10.4 -> 21.4 ms, throughput -24%, 5 minutes of
idle restored cold latency); on the bonnet at about 65% duty over 20 minutes it
did not engage (median 231 -> 233 ms, p95 234 -> 238 ms, no frame more than
1.3x the median). One run at room temperature is a baseline, not a thermal
characterization: rerun warm for a threshold estimate.

Usage: t_drift.py NET IMG.raw [MINUTES]
  NET      NET.blob and NET.meta from host/yolox.py
  IMG      picture to feed
  MINUTES  soak length, default 20
"""

import math
import pickle
import statistics
import sys
import time

import cdma
from myr import Chip
from shaves import Shaves, unpack

net, img = sys.argv[1:3]
minutes = float(sys.argv[3]) if len(sys.argv) > 3 else 20.0
meta = pickle.load(open(net + ".meta", "rb"))
blob = open(net + ".blob", "rb").read()
chip = Chip(6000000, "monitord")
print("clock", chip.clock(600))
shaves = Shaves(chip)
progs = unpack("yolo.prog")
for i in range(12):
    shaves.load(i, *progs[i])
chip.script(cdma.init())
for off in range(0, len(blob), 1 << 20):
    chip.send(meta["blob"] + off, blob[off : off + (1 << 20)])
chip.send(meta["tab"], meta["table"])
chip.send(meta["img"], open(img, "rb").read())


def whole():
    """@brief Run the whole program once; returns milliseconds."""
    t = time.time()
    failed = chip.prog(meta["prog"], meta["n"])
    if failed:
        raise SystemExit("stopped at entry %d" % (failed - 1))
    return (time.time() - t) * 1e3


samples = []
t_end = time.time() + minutes * 60
whole()  # warm-up outside the record
while time.time() < t_end:
    samples.append((time.time(), whole()))
cold_p50 = sorted(s for _, s in samples)[len(samples) // 2] if samples else 0.0
print("%d runs in %.1f min, cold-run median %.1f ms" % (len(samples), minutes, cold_p50), flush=True)

buckets = {}
start = samples[0][0]
for t, ms in samples:
    buckets.setdefault(int((t - start) // 60), []).append(ms)
rows = []
for m in sorted(buckets):
    v = sorted(buckets[m])
    rows.append(
        (m, len(v), v[len(v) // 2], v[int(len(v) * 0.95)])
    )
    print("min %3d: n %5d  p50 %7.1f ms  p95 %7.1f ms" % rows[-1], flush=True)

steady = statistics.median(r[2] for r in rows[: max(1, len(rows) // 3)])
steady_p95 = statistics.median(r[3] for r in rows[: max(1, len(rows) // 3)])
onset = next((r[0] for r in rows if r[3] > 1.3 * steady_p95), None)
late_p95 = statistics.median([r[3] for r in rows if onset is not None and r[0] >= onset]) if onset else steady_p95
throughput = (rows[-1][1] / rows[0][1] - 1) * 100 if len(rows) > 1 else 0.0
worst = max(r[3] / r[2] for r in rows)

if onset is None:
    print(
        "no drift signature: median %.1f -> %.1f ms, worst p95/p50 %.2fx, throughput %+.0f%%"
        % (rows[0][2], rows[-1][2], worst, throughput)
    )
    print('"not reached at this load" — rerun warm or at higher duty to bracket the threshold')
else:
    print(
        "duty-cycle signature: onset ~min %d, steady p50 %.1f ms (flat), late p95 %.1f ms (%.1fx), "
        "throughput %+.0f%% per minute"
        % (onset, steady, late_p95, late_p95 / steady, throughput)
    )
    print("the median hides it; watch p95 and throughput, then idle and confirm recovery")
