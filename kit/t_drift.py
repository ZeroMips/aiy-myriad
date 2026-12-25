# SPDX-License-Identifier: MIT
"""@package t_drift
@brief Sustained-load drift test: does the firmware thermal-manage this workload?

Runs the whole network repeatedly for N minutes, aggregates per-minute p50, p95
and throughput, and reports the duty-cycle signature: p95 separating from a flat
p50 (about half the runs slowed, interleaved) together with a throughput step.
On the NCS1 USB stick this engaged at about 10 minutes of full-utilization load
(median flat at 9.98 ms, p95 10.4 -> 21.4 ms, throughput -24%, 5 minutes of
idle restored cold latency); on the bonnet at about 65% duty over 20 minutes it
did not engage (median 231 -> 233 ms, p95 234 -> 238 ms, no frame more than
1.3x the median). One run at room temperature is a baseline, not a thermal
characterization: rerun warm for a threshold estimate. The signature is a
proxy; a transport/dispatch control and idle recovery are needed to investigate
its cause.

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

def detect(rows):
    """Return onset and contiguous drift rows, or no signature.

    Need two consecutive full minutes with p95 >30% above baseline,
    p50 within 10% of baseline, and mean throughput at least 10% lower.
    The first third is the comparison baseline, not a thermal sensor.
    """
    n_base = max(1, len(rows) // 3)
    baseline = rows[:n_base]
    steady = statistics.median(r[2] for r in baseline)
    steady_p95 = statistics.median(r[3] for r in baseline)
    steady_count = statistics.median(r[1] for r in baseline)

    def split(row):
        return row[3] > 1.3 * steady_p95 and 0.9 * steady <= row[2] <= 1.1 * steady

    for i in range(n_base, len(rows) - 1):
        a, b = rows[i : i + 2]
        if (b[0] == a[0] + 1 and split(a) and split(b)
                and (a[1] + b[1]) / 2 <= 0.9 * steady_count):
            end = i + 2
            while end < len(rows) and rows[end][0] == rows[end - 1][0] + 1 and split(rows[end]):
                end += 1
            return a[0], rows[i:end]
    return None, []


if not 3 <= len(sys.argv) <= 4:
    raise SystemExit("usage: t_drift.py NET IMG.raw [MINUTES]")
net, img = sys.argv[1:3]
try:
    minutes = float(sys.argv[3]) if len(sys.argv) > 3 else 20.0
except ValueError:
    raise SystemExit("MINUTES must be a positive finite number")
if not math.isfinite(minutes) or minutes <= 0:
    raise SystemExit("MINUTES must be a positive finite number")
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
    t = time.monotonic()
    failed = chip.prog(meta["prog"], meta["n"])
    if failed:
        raise SystemExit("stopped at entry %d" % (failed - 1))
    return (time.monotonic() - t) * 1e3


samples = []
whole()  # warm-up outside both the record and timed soak
start = time.monotonic()
t_end = start + minutes * 60
while True:
    t = time.monotonic()
    if t >= t_end:
        break
    samples.append((t, whole()))
print("%d runs in %.1f min, first-minute median reported below" % (len(samples), minutes), flush=True)

buckets = {}
for t, ms in samples:
    buckets.setdefault(int((t - start) // 60), []).append(ms)
rows = []
full_minutes = math.floor(minutes)
for m in sorted(buckets):
    v = sorted(buckets[m])
    row = (m, len(v), statistics.median(v), v[math.ceil(len(v) * 0.95) - 1])
    print("min %3d: n %5d  p50 %7.1f ms  p95 %7.1f ms" % row
          + (" (partial)" if m >= full_minutes else ""), flush=True)
    if m < full_minutes:
        rows.append(row)

# A partial final minute has fewer opportunities to run, not lower throughput.
# Avoid noisy p95 estimates or comparing windows with no observations.
if len(rows) < 3 or len(rows) != full_minutes or any(r[1] < 20 or r[2] <= 0 for r in rows):
    raise SystemExit("inconclusive: need at least 3 full minutes and 20 samples per minute")

onset, late = detect(rows)
throughput = (rows[-1][1] / rows[0][1] - 1) * 100
worst = max(r[3] / r[2] for r in rows)

if onset is None:
    print(
        "no duty-cycle signature under these thresholds: median %.1f -> %.1f ms, "
        "worst p95/p50 %.2fx, throughput %+.0f%%"
        % (rows[0][2], rows[-1][2], worst, throughput)
    )
    print("absence of this signature does not rule out other slowdown or thermal management")
else:
    steady = statistics.median(r[2] for r in rows[: max(1, len(rows) // 3)])
    late_p50 = statistics.median(r[2] for r in late)
    late_p95 = statistics.median(r[3] for r in late)
    late_throughput = (statistics.median(r[1] for r in late)
                       / statistics.median(r[1] for r in rows[: max(1, len(rows) // 3)]) - 1) * 100
    print(
        "possible duty-cycle signature: onset ~min %d, p50 %.1f -> %.1f ms, late p95 %.1f ms, "
        "baseline-to-late throughput %+.0f%% (first-to-last full minute %+.0f%%)"
        % (onset, steady, late_p50, late_p95, late_throughput, throughput)
    )
    print("compare a transfer/dispatch control and repeat after idle before attributing this to thermal management")
