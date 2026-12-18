# Lab notes

Progress log and measured facts, in the order things were found. The README has the overview and the quick start.

## Facts measured on the chip
- After the boot ROM all power islands are on (0x20EF002C = 0x7FFFF). SHAVE clocks are off (0x20FC0048 = 0), SHAVE resets held (0x20FC0050 = 0x10000), CPR clock bit 15 off.
- Working order: see `leon/dump1.c` (`dump_main`). Clock set 0x20FC0054, reset 0x20FC0050 (1 = released).
- SHAVE n registers at 0x20F00000 + 0x10000*n: 0x1000 control (0x804 halt, 0x800 run), 0x1004 status, 0x100C halt reason (0x3F000 after BRU.SWIH 0x1f),
  0x1010 clear status, 0x1024 program counter, 0x1180+4*i = register i (i18 argument/result, i19 stack, i30 return address). Register contents survive a chip reset.
- **SHAVE 0 runs code from its own CMX slice (0x70000000), but not from 0x701C0000**: there it stalls at +0x61 without executing anything. Reason unknown.
- Wire to the Pi (GPIO13): chip GPIO 1. Mode 0x20E30204 = 7, low 0x20E30080 = 2, high 0x20E30060 = 2.

## Traps
- Inline SPARC delay loops: clang ignored the flag clobber, comparisons after it were wrong. Keep the loop in its own function; the emulator checks this.
- `host/mkshave.py` + `leon/shave1.c` (results through reset delays) are superseded by the data channel and read the wrong halt-reason register (0x105C).
- Recording needs sched_rt_runtime_us = -1 (dump.py sets and restores it), otherwise Linux pauses 50 ms per second and pulses are lost.

## Vector test (2026-12-17)
`mac` (shave/src/mac.c): y[i] += x[i]*k on 4x4 floats, data at 0x70002000. 16 of 16 values bit-exact against float32 on the host for two data sets; control without the function leaves y unchanged.
Some recordings lose a single bit on the Pi side (a word with 31 bits); the checksum sent by the chip was identical in every run.

## SPI monitor (2026-12-17), the normal way to work now
- `leon/monitor.c` on the LEON, `kit/myr.py` (`Chip.read/write/peek/poke`) and `kit/shave.py` (`Shave0.load/call`) on the Pi. Build and emulator check: `python host/mkmon.py`.
- `kit/shavetest.py`: 100 random f1 calls and 100 random vector blocks (1600 floats) all bit-exact.
- SPI block: DesignWare SSI 3.22a at 0x20E40000. The boot ROM leaves it ready as a slave (8 bit, mode 0), only the data register +0x60 is used.
- Link test (`kit/spitest.py`): error-free up to 6 MHz, ~335 kB/s write, ~350 kB/s read. Errors from 8 MHz on, probably because the LEON polls every byte. Up to 3 stale bytes come before a reply.

## Linker, 12 SHAVEs, pictures, network, DMA (2026-12-17)
- Build: `host/mkprog.py NAME ENTRY 12 -O3` compiles, assembles and links `shave/src/NAME.c` for every slice into `build/NAME.prog` (`host/shv.py`; loops, branches and several functions work). Run on the kit: `./kit.sh SCRIPT files..` (Python side: `kit/shaves.py`, `kit/myr.py`). Emulator check of the monitor: `host/mkmon.py`.
- Slice layout: +0 stop stub (return address), +0x10 code and constants, +0x8000 data, stack from +0x1FFF0 down. SHAVE n uses slice n.
- `kit/t_sq.py`: loop function on 12 SHAVEs, 360 results right.
- `kit/t_sobel.py`: edge filter 320x240, every pixel equal to numpy. Calculation only: 1 SHAVE 2.44 ms, 12 SHAVEs 0.20 ms, Pi Zero (gcc -O3) 2.3 to 2.8 ms.
- `kit/t_net.py`: own CNN for MNIST digits (`host/train.py`, `shave/src/net.c`), 9875 of 10000 right, all 100000 outputs bit-exact to the reference `host/refnet.c`. Calculation only: 1 SHAVE 0.865 ms, 12 SHAVEs 0.072 ms per digit, Pi Zero 0.79 ms.
- DMA: Synopsys DW_ahb_dmac at 0x20200000 (channel stride 0x58). SPI 0 handshakes: receive 11, send 10. `Chip.send/fetch` use it. Error-free: send up to 16 MHz, fetch up to 12.5 MHz (21 MHz send and 13.8 MHz fetch fail); defaults 13.8/10 MHz. 62 MB soak test without error (`kit/t_soak.py`), link test `kit/t_spidma.py`.
- Trap: the SPI DMA request line must be switched on (DMACR) only after the channel is armed, otherwise an old request puts one 00 byte in front of the data.
- All times are with the clocks the boot ROM leaves behind; no PLL is set up by us. Not used yet: DDR, the CMX DMA, the hardware filters.

## Clock and DDR (2026-12-17)
- Crystal 12 MHz. PLL control word (PLL 0 at 0x10F00050, PLL 1 at 0x10F00058): `12 * 2(F+1) / ((R+1) * 2^OD)`, F = bits 11-17, R = 6-10, OD = 4-5; VCO 800 to 1600 MHz. Status at +4, locked = 0xB. Bypass: 0x10F00034 bit 0 (PLL 0), bit 1 (PLL 1). The boot ROM leaves 222 MHz, Google runs 600 MHz (0x18810). `Chip.clock(600)`.
- `kit/t_clock.py`: 222, 300, 396, 504 and 600 MHz all bit-exact; time x MHz constant. No voltage change is done by us; none was found in Google's clock function either.
- DDR: 512 MB at 0x80000000. The boot format can run a function while loading (opcode 0xBA); `host/withddr.py` puts Google's DDR start-up program (private, not in git) in front of our monitor: `Chip(6000000,'monitord')`. It also starts PLL 1 at 366 MHz.
- `kit/t_mem.py`: 3 passes over 512 MB without a wrong word, controls found. Plain SHAVE access without the internal DMA: read about 1000 MB/s, write only 57 MB/s.
- SPI at 600 MHz (`kit/t_spidma.py 600`): send fine up to 50 MHz requested (2 MB/s), fetch up to 21 MHz (1 MB/s), 25 MHz fails. Defaults then 32/16 MHz.
- `host/syms.py PATTERN`: the few symbols left in Google's image.

## Internal DMA (DDR <-> CMX)
`kit/cdma.py`, test `kit/t_cdma.py`. Controller at 0x78802000, 4 channels, 48-byte orders in CMX with 2D rectangles, about 600 MB/s each way. Traps: the start register needs one 64-bit store (`std`); without the MSS clocks (0x30F1003C/40) DDR reads hang and writes vanish silently. Completion flags in 0x78802108: bit 13+ch; channel 3 wraps to bit 0.

## YOLOX-Tiny on the chip (2026-12-18)
Whole network on the Myriad: **272 ms per picture** (416x416), all 11.8 million values bit-exact to the simulation on the host, same detections as the original 32-bit network (scores within 0.01, boxes within 2 px).

- `shave/src/yolo.c`: building blocks (convolution any k/stride with SiLU, add, 2x upscale, max pool 5/9/13, focus). 16-bit floats, pictures as planes of 8 channels `[plane][y][x][8]`. The same file compiles on the host (`-DHOST`). Build: `host/mkprog.py yolo work 12 -O3 -fnative-half-type`.
- `host/yolox.py MODEL OUT`: plans tiles for the SHAVEs (output-channel groups x rows x columns, double buffering where it fits), places all layers in DDR (joined layers share memory, no copies), writes `OUT.blob` (weights, DMA orders, jobs, program) and `OUT.meta`. `SHAVES=1,...,11` picks the SHAVEs (default 1-11, see SHAVE 0 below).
- LEON monitor op 7 runs a program from DDR: start DMA chain, wait for DMA, start SHAVEs, wait for SHAVEs.
- `host/sim.c` (`build/sim`, via `host/sim.sh NET IMG OUT`): runs the same blob on the host: DMA orders, SHAVE jobs, and checks that no DMA touches memory a busy SHAVE uses.
- `host/cmpnet.py`: every layer against onnxruntime. `host/ortboxes.py`: reference boxes. `host/mkimg.py`: photo -> 416x416 BGR, grey border.
- Kit: `t_yolo.py NET IMG [REF|-]` (per-layer times, bit comparison, boxes via `kit/yolo_post.py`).
- Model: `yolox_tiny.onnx` from the YOLOX releases (Apache 2.0), see Quick start.

Traps found on the way:
- `__fp16` vectors without `-fnative-half-type` compile to **integer** arithmetic (`VAU.MUL.i16`).
- `switch` jump tables are miscompiled (relative entries used as absolute addresses): build with `-fno-jump-tables` (now in `host/shv.py`).
- The SHAVE flushes 16-bit results to zero (sign kept) when the exact value is below 2^-14, even if it would round up; inputs below that count as zero. Otherwise IEEE round to nearest. The host build models this in `MUL/ADD/SUB`.
- Right after a start the SHAVE halt register still shows the last stop: the job carries a done mark; the halt register can carry extra bits (0x200, 0x8), so only `&0x3f000` is checked.
- Slice 12 holds Google's DDR start-up code and the LEON trap table: do not overwrite. Order lists live in slice 13.
- DMA interrupts off (`+0x80 = 0`): completion bits appear anyway. DMA channel 0 is not used (Google: "Don't use agent 0").
- **SHAVE 0 is not used yet**: during overlapping DMA/compute it ends up running somewhere else or with garbage (only SHAVE 0, cause unknown). With SHAVEs 1-11 everything is exact.

Open: SHAVE 0; hand-written inner loop (now ~2.3 multiplications per cycle, the hardware can do 8); box decoding on a SHAVE (now 0.7 s in Python on the Pi); camera.
