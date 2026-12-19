# Own code on the Myriad 2 (MA2450) of the Google AIY Vision Kit

The Vision Bonnet of the AIY Vision Kit carries an Intel Movidius Myriad 2 (MA2450): one LEON (SPARC) control core,
12 SHAVE vector cores, 2 MB on-chip memory (CMX) and 512 MB DDR. Google only ships a closed firmware for it that runs
their own model format. This repository boots **our own code** on the chip, from the Raspberry Pi over SPI, and runs:

- C functions compiled for the SHAVEs, on all 12 cores, with the internal DMA between DDR and CMX
- an image filter, a small MNIST network and the full **YOLOX-Tiny** object detector:
  **228 ms per 416x416 picture**, every one of the 11.8 million intermediate values bit-exact to a simulation on a Linux machine,
  same detections as the original 32-bit network

It is a hobby research project, not a product: the code is terse, the notes below are lab notes, and things may break.
It was developed together with Claude Code (Anthropic's coding assistant): Claude wrote most of the code and notes,
Dirk Eibach directed the work, did the hardware side and ran every test on the kit.
Nothing is flashed: our program lives in RAM, and a reboot of the Pi brings Google's firmware and driver back.

## What you need
- An AIY Vision Kit (Pi Zero W + Vision Bonnet) running the AIY image, reachable by SSH with sudo, `python3-spidev` installed.
  Our tools detach Google's `aiy-vision` driver while they run; reboot the Pi afterwards.
- A Linux machine (called "host" below) with `python3` (`pip install -r requirements.txt`), `gcc`, `curl`, `innoextract` and `podman` (for Wine).
- **The SHAVE compiler is not included** (it is Intel's). Oddly enough, a copy ships inside a public Lenovo driver package
  for a laptop with a Myriad chip. `tools/get-tools.sh` downloads it, extracts only the compiler files, checks them
  against `tools/tools.sha256`, builds a small loader (`shave/host.c`) and a Wine container image without network access.
- **Google's firmware is not included either.** We reuse its DDR start-up code. `tools/get-firmware.sh` copies it from
  your own kit (`/lib/firmware/myriad_fw.mvcmd`); tested with the version in `tools/firmware.sha256`.

Both land in git-ignored folders (`shave/mvc/`, `private/`). Please don't commit or redistribute them.

## Quick start
```sh
export KIT=pi@raspberrypi.local          # your kit; KIT_SSH="-i key ..." for extra ssh options
tools/get-tools.sh && tools/get-firmware.sh
python3 host/mkmon.py                    # LEON monitor, checked in an emulator -> build/probe_monitor.mvcmd
python3 host/withddr.py monitor          # + Google's DDR start-up -> build/probe_monitord.mvcmd
./kit.sh t_sq.py build/sq.prog           # after: python3 host/mkprog.py sq sq 12 -O3   (12 SHAVEs, small loop)

# YOLOX-Tiny
mkdir -p build/yolox
curl -fL -o build/yolox/yolox_tiny.onnx https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_tiny.onnx
python3 host/mkprog.py yolo work 12 -O3 -fnative-half-type          # SHAVE kernels -> build/yolo.prog
python3 host/yolox.py build/yolox/yolox_tiny.onnx build/yolox/t11   # plan -> t11.blob, t11.meta
python3 host/mkimg.py photo.jpg build/yolox/p1.raw
gcc -O3 -w -DHOST -mavx2 -mf16c -fexcess-precision=16 -ffp-contract=off -fno-strict-aliasing host/sim.c -o build/sim
host/sim.sh build/yolox/t11 build/yolox/p1.raw build/yolox/p1.ref  # optional: simulation on the host (~15 s)
./kit.sh "t_yolo.py t11 p1.raw p1.ref" build/probe_monitord.mvcmd build/yolo.prog \
    build/yolox/t11.blob build/yolox/t11.meta build/yolox/p1.raw build/yolox/p1.ref
```
`t_yolo.py` prints per-layer times, compares every layer with the simulation (use `-` instead of `p1.ref` to skip that)
and lists the detected objects. Then reboot the Pi.

# Live camera
The Pi starts the camera (raspistill), the Myriad receives it over MIPI, runs YOLOX on every frame it
processes and passes the frames on to the Pi, whose camera keeps working:
```
python3 host/yolox.py build/yolox/yolox_tiny.onnx build/yolox/cam -cam   # plan with the camera layer
./kit.sh "t_live.py cam 20 -save" build/probe_monitord.mvcmd build/yolo.prog \
    build/yolox/cam.blob build/yolox/cam.meta
```
`t_live.py` also has `-led` (the button's LED shows whether a person is seen, a debug indicator) and `-view`
(a web page on port 8080 with the picture the network sees and its boxes, to aim the camera; it slows the
network loop to about 1.7 fps because the picture is fetched for each shown frame).
About 0.35 s per frame (2.9 fps; the network about 230 ms). The monitor passes every frame on to the Pi, also
while the network runs, and picks out the candidate boxes on the chip. `kit/camera.py` has the camera
path; the register values come from running Google's firmware functions in `host/lemu.py`
(`host/mipiinit.py`, `host/txinit.py`; needs the firmware). Never give raspistill `-o /dev/null` as root
(see the lab notes). Then reboot the Pi.

## Layout
- `leon/`: C for the LEON (built with zig as SPARC v8): `monitor.c` is the SPI monitor used for everything now.
- `shave/src/`: C for the SHAVEs (`yolo.c` = YOLOX kernels). `shave/movi.sh` runs Intel's compiler in the container.
- `host/`: host tools: builders (`mkmon.py`, `mkprog.py`, `shv.py`, `withddr.py`), emulator, YOLOX planner (`yolox.py`), simulator (`sim.c`).
- `host/lemu.py`: SPARC V8 emulator (integer unit and FPU) that runs single functions of Google's firmware and
  logs their register accesses; `host/raw2png.py` develops a raw camera frame.
- `kit/`: runs on the Pi: `myr.py` (boot, SPI, DMA), `shaves.py`, `cdma.py`, `camera.py` (MIPI receiver, CIF,
  LCD, MIPI transmitter), tests `t_*.py`, live detection `t_live.py`.

The C sources are in Linux kernel style, the Python scripts in PEP 8 (formatted with `black -l 100`; the ones in
`kit/` stay compatible with the kit's Python 3.7). Both carry Doxygen comments: `doxygen Doxyfile` writes
`build/doc/html/index.html`.

## History
Dec 2026: first own C function on SHAVE 0 (results smuggled out over a GPIO pin), then an SPI monitor,
linker and 12 SHAVEs, SPI DMA, PLL setup (600 MHz), DDR, the internal DMA, YOLOX-Tiny, then the camera.
The early GPIO-recording tools (`run.sh`, `kit/dump.py`, `host/mkdump.py`, `host/dec.py`) are kept for reference.

Details, measured register facts and every trap found on the way: [docs/lab-notes.md](docs/lab-notes.md).

## Status
Works: boot over SPI, 600 MHz, DDR, all 12 SHAVEs, SPI and internal DMA, YOLOX-Tiny (228 ms, bit-exact),
the camera (MIPI in, frames in DDR, every frame passed on to the Pi) and live YOLOX on camera frames
(2.9 fps, boxes picked out on the LEON).
Speed: the convolutions use the vector unit's multiply-accumulate instructions, which the compiler never emits,
in a software-pipelined assembly loop (1.63 cycles per vector multiply-accumulate; 280 -> 228 ms, and closer to a
32-bit reference than before). Findings (three interleaved accumulators, a 7-cycle gap the assembler does not
enforce, no 128-bit loads, an on-chip profile of where the time goes, a planner cost model fitted to it, sharing
weights between SHAVEs) are in the lab notes, section "Speed".
Open:
- SHAVE 0 misbehaves while DMA and computation overlap, so YOLOX uses SHAVEs 1-11.
- Full-size sensor modes (`raspistill -md 0` and the like): the monitor follows the switch, but the stills
  come out mixed, because the Pi switches before we can see it (Google uses an I2C sniffer for that).
  Use `-md 4`, the default: full-size stills are then the 1640 x 1232 image upscaled. See the lab notes.

Related work: [npunlock](https://github.com/hsfzxjy/npunlock).
