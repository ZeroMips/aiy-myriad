# SPDX-License-Identifier: MIT
"""@package t_cam18
@brief Which registers show the LCD and the transmitter at work? With the monitor
serving the camera (mode 4, every frame passed on), the LCD block, the transmitter
block and the top of the MIPI block are read many times; registers whose value
changes are listed with the values seen and, for each sample, the time since the
last frame end (when the monitor starts the LCD).

Usage: t_cam18.py [SAMPLES] [-- RASPISTILL OPTIONS]   (with options, e.g. "-md 0" for
full-size stills, a summary per sensor mode: highest LCD line, LCD states, transmitter
counter range)
"""

import sys
import time

import camera
from myr import Chip

args = sys.argv[1:]
options = args[args.index("--") + 1 :] if "--" in args else None
args = args[: args.index("--")] if "--" in args else args
samples = int(args[0]) if args else 400
chip = Chip(6000000, "monitord")
chip.clock(600)
if options:
    options = ["-tl", "2000", "-o", "full_%02d.jpg"] + options
sensor = camera.Sensor(chip, (0x83000000, 0x83400000, 0x83800000), options)
LCD = 0x30FC0000
BLOCKS = [(LCD, 64), (LCD + 0x2000, 32), (camera.MIPI, 64), (camera.MIPI + 0x600, 64)]
print("camera running", flush=True)
seen = {}
modes = {}
try:
    last_frames, last_t = sensor.frames(), time.time()
    for _ in range(samples):
        values = []
        for base, n in BLOCKS:
            values += [(base + 4 * k, v) for k, v in enumerate(chip.read(base, n))]
        frames, t = sensor.frames(), time.time()
        if frames != last_frames:
            last_frames, last_t = frames, t
        age = int((t - last_t) * 1000)
        for a, v in values:
            seen.setdefault(a, []).append((v, age))
        regs = dict(values)
        mode, pending = chip.script([("r", camera.CAM_MODE), ("r", camera.CAM + 0x40)])
        m = modes.setdefault((mode, pending), {"n": 0, "line": 0, "states": set()})
        m["n"] += 1
        m["line"] = max(m["line"], regs[LCD + 0x10])
        m["states"].add(regs[LCD + 0x18] >> 12)
finally:
    sensor.stop()
print("mode now %d, switches %d" % (chip.peek(camera.CAM_MODE), chip.peek(camera.CAM_SWITCHES)))
print(
    "LCD heights - 1 (0x201C 0x2034 0x24 0x410):",
    " ".join(str(chip.peek(LCD + r)) for r in (0x201C, 0x2034, 0x24, 0x410)),
)
for m in (0, 1):
    base = camera.CAM + 0x100 + 0x600 * m
    head = chip.read(base, 8)
    n = 8 + 2 * (head[6] + head[7])
    words = chip.read(base, n)
    heights = [words[k + 1] for k in range(8, n, 2) if words[k] in (LCD + 0x201C, LCD + 0x24)]
    print("block %d: head %s, %d words, LCD heights - 1 in it: %s" % (m, head, n, heights))
for (mode, pending), m in sorted(modes.items()):
    print(
        "mode %d%s: %d samples, highest LCD line %d, LCD states %s"
        % (
            mode,
            ", output switch pending" if pending else "",
            m["n"],
            m["line"],
            sorted(m["states"]),
        )
    )
if options:
    sys.exit()
for a in sorted(seen):
    vals = {v for v, _ in seen[a]}
    if len(vals) > 1:
        print(
            "%08x: %3d values, e.g. %s"
            % (a, len(vals), " ".join("%x@%dms" % (v, age) for v, age in seen[a][:12]))
        )
