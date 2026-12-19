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

## Camera input (2026-12-18)
- The camera ribbon goes to the bonnet. **While our code runs on the Myriad the Pi gets no picture**
  (`raspistill`: "No data received from sensor", and it then waits forever). So the Myriad sits in the
  data path: it receives the CSI-2 stream and has to send it on to the Pi itself (MIPI_TX blocks). The
  Pi still detects the sensor (`vcgencmd get_camera`), so it probably sets the sensor up over I2C.
  Google's firmware also contains an IMX219 driver (`bonnet/drivers/imx219/imx219.cc`).
- Addresses (from Google's debug prints): MIPI block 0x30C00000 (D-PHY error status +0x220..0x228,
  receiver 0 error counters +0x340..0x360, one block every 0x100 from +0x300 to +0x700, reset value
  0x00320000); SIPP input buffers 0x30C20000 (0x1C apart), output buffers 0x30C30000, SIPP control
  0x30C40000.
- Clock domains (table 0x805dbd68; enable / disable / state; resets with 1 = released):
  CSS 0x10F00008 / 0x10F00028 / 0x10F00000, resets 0x10F00010; MSS 0x30F10044 / 48 / 3C, resets
  0x30F10040; UPA 0x20FC0054 / 58 / 48, resets 0x20FC0050; SIPP 0x30C10044 / 48 / 3C, resets 0x30C10040;
  AUX 0x10F000F0, resets 0x10F000F4. The MIPI blocks are in the SIPP domain.
- Power islands (control 0x20EF0020/24/28, state 0x20EF002C): 0 CSS_DIGITAL, 1 RETENTION, 2 USB,
  3..14 SHAVE 0..11, 15 PMB, 16 MSS_CPU, 17 MSS_AMC, 18 MSS_SIPP, 19 DSS. All on after boot.
- Clock bit names: SIPP domain bits 0..27 = SIGMA, (LSC), (RAW), DEBAYER, DOGLTM, LUMA_DNS, SHARPENING,
  CHROMA_GEN, MEDIAN, CHROMA_DNS, COLOR_COMB, (LUT), EDGE_OP, CONV, HARRIS, UPFIRDN0..2, MIPI_TX0, TX1,
  MIPI_RX0..3 (20..23), MIPICTRL (24), RESERVED, SIPP_APB, SPMP_APB. MSS bit 18 = MSS SIPP.
- Switching on (`kit/t_cam3.py`, Google's sequence): CPR 0x10F00008 |= 0x6001000E, 0x10F0000C |= 0x40;
  MSS clocks and resets on (0x30F10044, 0x30F10040); SIPP clocks and resets on (0x30C10044, 0x30C10040).
  Before that the whole 0x30C00000 area reads 0 and ignores writes.
- **The receiver works** (`kit/t_cam5.py 912`): with the steps below, controller 0 sees the camera's
  packets while `raspistill` runs: last header +0x338 = 0x2B080233 (RAW10, 2050 bytes per line =
  1640 pixels, the IMX219's binned 1640x1232 mode), lane status +0x210 toggles. Error counters
  (+0x340..0x360) stay at 1..3 at 912 Mbit/s; at 373 they run into the thousands.
- Google's design (passthrough driver `bonnet/drivers/passthrough/passthrough.cc`, 0x8006a760 and
  0x8006a83c): MIPI RX controller 0, 2 lanes, RAW10, 373 or 912 Mbit/s (a flag picks it) -> CIF0
  (0x30FA0000) writes frames to memory -> LCD controller (0x30FC0000) -> MIPI TX controller 3 -> Pi.
  An I2C sniffer (`bonnet/drivers/i2c/i2c_slave_sniffer`) follows the Pi's commands to the sensor;
  the Pi sets the sensor up itself.
- `host/lemu.py`: SPARC V8 emulator (integer unit, little-endian, register windows) that runs single
  functions of Google's image and logs all hardware accesses. `host/mipiinit.py rx 912` prints what
  `DrvMipiInit` (0x80404500) writes. The transmitter's set-up uses floating point (0x80404104), which
  lemu.py can't do yet.
- MIPI configuration clocks are needed, else the D-PHY stays dead (status +0x250 = 0): aux clock config
  registers 0x10F00070 + 4 * bit = source << 28 | numerator << 16 | denominator, enable bits in
  0x10F000F0. Google (0x803b9d50): MEDIA (bit 19) source 6 at 1/1, MIPI_ECFG + MIPI_CFG (bits 22, 23)
  source 6 at 1/12, via `DrvCprAuxClocksEnable` 0x80401788.
- Receiver set-up for controller 0 (from `DrvMipiInit`): D-PHY test interface (+0x230 clear, +0x234
  clock, +0x238 enable, +0x240 data, +0x250 data out): clear pulse; PHY control +0x200 = 0x1, 0x10001,
  0x01010101; test register 0x44 (frequency range) = 0x14 for 912 Mbit/s (0x4A for 373); then
  controller +0x300 = 0x0F3F0015, +0x334 = 8, +0x3A0 = 0x800.
- **Frames land in DDR** (`kit/t_cam6.py`, 2026-12-18): receiver 0 -> CIF0 -> 0x81000000, 1640 x 1234
  16-bit pixels (10 used; 2 lines of sensor embedded data first). `host/raw2png.py` develops it
  (BGGR, black level 64, grey-world white balance): a clean picture of the living room. Steps, all
  from Google's code run in lemu.py:
  - aux clocks also for CIF0 (bit 7) and LCD (bit 9), source 6 at 1/1;
  - routing (0x80404dec(0, 0)): 0x30C10000 |= 1, 0x30C10004 |= 1, 0x30C1000C = 0 (receiver 0 -> CIF);
  - CIF0 set-up (0x804009b0): windows +0x174..0x18C and +0x2C..0x38 (width-1, lines-1), +0x10 = 1,
    +0x14 = 0x100, +0xD8 = 0x1A (RAW10 input), DMA +0xE4/+0xF0 address, +0x100/+0x104 size,
    +0xE8/+0xEC line stride (bytes), +0xE0 = 0x600, +0x18/+0x1C size, +0x00 = 0x100001;
  - start (0x8006b6bc, 0x8040093c): +0x0C = 0xFFFFF (clear status), +0xE0 |= 1 (DMA on, without it
    the CIF counts lines but writes nothing), +0x00 = 0x100001. Status +0x04, line counter +0x20.
  - The CIF writes the frame again and again into the same buffer (Google swaps buffers in the frame
    interrupt, 0x8006acdc, with 0x80400968).
- **Live YOLOX on camera frames** (`kit/t_live.py NET [FRAMES] [-save]`, 2026-12-18): plan with
  `host/yolox.py MODEL OUT -cam`. The first layer (op 5 `OP_CAMERA` in `shave/src/yolo.c`, 156 jobs on
  11 SHAVEs) reads the raw frame at 0x83000000, averages 4x4 raw pixels (4 B, 8 G, 4 R) per output pixel
  and maps them through a colour table (3 x 1024 bytes at `meta["lut"]`: black level, white balance,
  gamma) to the 416 x 312 BGR picture; the grey border below stays. Camera layer + YOLOX-Tiny: **275 ms**
  on the chip (camera layer ~4 ms, mostly reading 4 MB). Host simulation of the camera layer equals a
  numpy reference byte for byte.
  - Per frame on the Pi: colour table from 8 raw line pairs every 4th frame (~115 ms over SPI, grey
    world + 98th percentile of green), boxes ~450 ms (object values in one read, then the class scores
    of all candidates in one batched request: `kit/yolo_post.py` prefetch). About 0.75 s per frame.
  - Layer outputs use 0x80100000..0x81780000: the raw frame must not be at 0x81000000 any more.
- CIF0 details (`kit/camera.py`, `kit/t_cam7.py`):
  - After a frame the DMA stops; re-arm as Google does (+0xE0 = 0x600, +0xDC = 1, address, +0xE0 = 0x601).
  - Re-armed in the middle of a sensor frame, it starts with whatever line comes next (seen as both colour
    gains at 0.6: Bayer phase shifted by a line). So re-arm in the vertical blanking: +0x28 =
    0xFFFF0000 | current sensor line, it stays at the last line (0x4D2) for ~8 ms; the monitor's `=` wait
    does it on the chip.
  - +0x20 counts frames (~29.5 per second), +0x108 counts down the bytes left, +0xE0 bit 1 = DMA busy,
    status +0x04 bit 2 = DMA finished (not frame end).
  - The monitor got a fourth script command, `&` (wait until any bit of a mask is set).
- **The sensor stops after 10 to 20 s** (`kit/t_cam8.py`): raspistill gets no frames ("No data received
  from sensor") and the Pi turns the sensor off, in the middle of a frame. Restarting (`camera.Sensor`,
  `kit/t_cam9.py`, `t_cam10.py`, `t_cam11.py`):
  - the receiver/CIF stay stuck: reset pulses on the MIPI blocks (0x30C10040 bits 18..24) and the media
    subsystem (0x30F10040), then the whole clock set-up again (the MSS reset clears it), then receiver and
    CIF;
  - right after the old raspistill ends, a new one does not start the sensor (no packets at all); after a
    pause of a few seconds it does. One restart costs ~5 s.
  - A raspistill left running keeps the camera: every new one exits at once with code 70.
  - Real fix: pass the frames on to the Pi (LCD controller + MIPI TX 3, as Google does), then the Pi's
    camera stack is happy and the preview works again.
- **Frames passed on to the Pi** (`kit/t_cam12.py`, `camera.start_output()`, 2026-12-18): DDR -> LCD
  controller (0x30FC0000) -> MIPI TX controller 3 (D-PHY 2, 2 lanes, 912 Mbit/s) -> Pi, values from
  `host/txinit.py` (Google's passthrough functions in lemu.py, which now has the FPU: Google's
  `DrvMipiInit` computes the TX PLL in floating point, 0x804041a0). The Pi takes normal photos
  (1640 x 1232) through the Myriad, with its own exposure and white balance.
  - TX 3: +0x600 = 0x0F3F0017, +0x608 = 0x2B << 16 | 2 * width (RAW10 lines, bytes in memory),
    +0x60C = lines, +0x610 = 0x12 << 16 | 2 * width, +0x614 = 1 (one line of embedded data); D-PHY 2
    PLL via test registers 0x17/0x19/0x18 (12 MHz reference), lock = +0x260 bit 2. Routing:
    0x30C10000 |= 0x808, 0x30C10008 = 8. Aux clock bit 12 (0x10F000A0 = source 2 at 1/1).
  - The LCD sends one frame and stops (its DMA counts down to 0, +0x45C 0x603 -> 0x601, line counter
    +0x10 stays at the last line): start it again for every frame, as Google does from the CIF frame
    interrupt (0x8006a950): layer off, +8 = 8, layer (+0x460.. address, size, stride, +0x45C = 0x601),
    start (+0x2000 = 0x40004, +0 = 0x8EC46, +0x2044 = 1). Google passes the picture height (1232) to the
    LCD, from the start of the CIF buffer.
  - Two buffers: in each blanking the CIF goes on in the other one and the LCD sends the one just
    finished. `next_frame()` first waits for the frame counter to go up: re-arming twice in one
    blanking swapped the buffers twice and sent unwritten memory.
  - raspistill must stay in the mode the CIF is set up for (`-md 4`, captures `-w 1640 -h 1232`);
    a full-size capture switches the sensor to 3280 x 2464 (Google follows that through its I2C
    sniffer; we don't yet).
  - **Never give raspistill `-o /dev/null`** as root: once it gets frames it finishes a capture and
    renames its file onto `/dev/null`, which becomes a JPEG (scp, sftp and much else then fail). Fixed on
    the kit with `rm /dev/null; mknod -m 666 /dev/null c 1 3`; raspistill without `-o` saves nothing.
- With the output, `kit/t_live.py` runs without sensor restarts (80 frames in a row), and the Pi can take
  photos at the same time (`t_live.py cam 25 -- -tl 4000 -w 1640 -h 1232 -o tl_%02d.jpg`). The Pi gets a
  frame only when the host re-arms (once per detection loop and while waiting for buffer A), so its
  stream is a few frames per second.
- **The monitor serves the camera** (`cam_poll()` in `leon/monitor.c`, 2026-12-18): instead of an
  interrupt handler (we don't know the LEON's interrupt controller yet), the monitor checks the CIF frame
  counter in every loop it waits in (SPI, DMA, SHAVE and command waits, idle). At a frame end, in the
  blanking, it re-arms the CIF and restarts the LCD with the finished frame. Three buffers: the CIF
  alternates between buffers 1 and 2; when the host asks (`CAM_GRAB` = 1) the next frame goes into
  buffer 0, which the network reads and nothing else writes. State at 0x701DE000 (`kit/camera.py`
  `Sensor` with three buffers: `request()`, `wait()`, `frames()`). Emulator test in `host/mkmon.py`.
  - Result (`t_live.py cam 30`): the Pi gets every frame, also while the network runs; 0 restarts;
    waiting for a fresh frame 17 ms (requested right after the network, it arrives while the Pi decodes
    the boxes); loop 0.76 s = 1.32 fps (was 0.85 s).
  - `kit/t_cam14.py`: frames passed on vs frame ends at the CIF, per activity (idle, network, fetch,
    scripts): equal. The sensor's rate depends on the exposure: 15.9 fps in the evening room (the Pi's
    exposure gets long), 30.2 fps with `-ss 10000 -ag 4` (90 of 91 passed on).
- **Box decoding on the LEON** (2026-12-18): the last program entry (kind 4, `decode_heads()` in
  `leon/monitor.c`) goes through the three heads with integer compares only (16-bit floats compared by
  an order key): cells whose object logit and best class logit reach a threshold a little below
  logit(0.3) give one 16-byte row (head, cell, class, the two logits, x y w h). The Pi reads only the
  rows and does the exact scores, boxes and overlap removal (`kit/yolo_post.py` `decoded()`), so the
  boxes are the same as from the whole heads. The planner appends the entry (`meta["dec"]`), the
  simulator runs it too. On YOLOX's example photo (`assets/dog.jpg` of the YOLOX repo) the simulator's
  rows match a model of `decode_heads()`, and their boxes the whole-heads decoding (48 rows, 5 boxes).
  - On the chip (`t_yolo.py t11 dog.raw -`): 48 rows, the same as the simulator; boxes in 23 ms instead
    of 431 ms, the same boxes; the network takes ~3 ms longer (280 ms).
  - Live (`t_live.py cam 40`): 2.39 fps (was 1.32), 0 restarts, the Pi gets every frame. Left per frame:
    network 284 ms, waiting for the next frame 60-90 ms at the evening's 16 fps, rows 25 ms, colour
    table every 4th frame ~100 ms.

## Sensor mode switches and frame markers (2026-12-18)
- With `-md 0` the Pi switches the IMX219 to 3280 x 2464 for each still (about 0.65 s); the receiver's
  packet header register (MIPI+0x338) then shows 4100-byte lines (0x2B10042B instead of 0x2B080233).
  The monitor follows that (`cam_switch()` in `leon/monitor.c`): mode blocks written by `kit/camera.py`
  (line length, sizes, buffers, CIF writes, output writes) at 0x701DE100 + 0x600 * mode; the CIF is
  re-armed only in the new mode's blanking, the output switched only at the first frame of the new mode
  while the LCD is idle. Emulator test in `host/mkmon.py`. `kit/t_cam15.py` logs it during a timelapse.
- **Frame start/end markers are sent.** The Linux driver of Intel's Keem Bay
  (`drivers/gpu/drm/kmb/kmb_regs.h`) has the same transmitter design: +0x600 control (0x0F3F0017:
  enable, bit 2 CSI mode, LCD as source, 2 lanes), +0x604 sync config (6: frame and line counters on),
  +0x608.. the sections (data type << 16 | word count, lines). Test with patterns through the LCD
  instead of camera frames (`kit/t_cam17.py`), the Pi taking a photo every 2 s in mode 4: full frames
  come out exactly; frames of 600 lines give the new pattern only in the top 600 lines, old content
  below. So in preview the Pi's stream restarts at each frame start.
- A new frame size needs the **whole output set-up** (D-PHY 2, transmitter, PLL and its lock, routing,
  LCD timing; `output_setup()` in `kit/camera.py`), as Google redoes it on a mode change. Rewriting only
  the controller and LCD registers does nothing while the output runs (`kit/t_cam16.py`) or gives the Pi
  black frames (`t_cam17.py -regs`).
- LCD registers found (`kit/t_cam18.py`): 0x30FC0010 is the line being sent, 0x30FC0018 bits 12..15 the
  state (5 sending, 6 done), its low bits count frames. In full-size mode the LCD sends all 2464 lines,
  1232 again after the switch back; the full-size buffers are written completely.
- **Full-size stills still come out mixed**, in two ways: the first holds the lower half of one
  full-size frame and the upper half of the next (in still mode the Pi does not start its picture at
  our frame start); later ones are 2x2 tiles of preview frames (the Pi's receiver already expects
  4100-byte lines while we still send preview frames). We only learn about a switch from the sensor's
  first new frame, the Pi decides earlier. Google's firmware listens to the Pi's I2C writes to the
  sensor (`bonnet/drivers/i2c/i2c_slave_sniffer`) to know in time.
- **Decision: stay with `-md 4`** (the default of `kit/camera.py`): full-size stills are the binned
  1640 x 1232 image upscaled, which looks fine, and detection never needs the full mode. An I2C sniffer
  is not planned; the mode switch code stays in.

## Speed: where the time goes, multiply-accumulate (2026-12-18)
- Per-layer times (`t_yolo.py t11 p1.raw - -v`, about 4 ms Pi round trip per layer subtracted)
  against each convolution's multiplications: overall **1.84 multiplications per cycle per SHAVE**
  (11 SHAVEs, 600 MHz). The ceiling of today's loop (`VAU.MUL.f16` + `VAU.ADD.f16`, one vector
  instruction per cycle) is 4. The big 3x3 layers reach ~2.5 (the four 96->96 at 52x52 of the head:
  55 ms together); several 1x1 layers only 0.15-0.9 (720: 96->96 at 52x52, 25 M multiplications,
  12 ms measured, 3 ms planned; also 724, 729, 733, 737): there the arithmetic is not the problem.
- The vector unit's multiply-accumulate (`shave/src/mact.c`, `kit/t_mact.py`): `VAU.MACPZ.f16 a b`
  starts, `VAU.MACP.f16 a b` adds, `VAU.MACPW.f16 d a b` adds and writes. Inline asm with `"r"`
  constraints gives vector registers; there are no compiler builtins.
  - With 3 NOPs between them: product rounded to 16 bits, then the sum rounded, exactly as
    `MUL`/`ADD` in yolo.c (800 of 800 lanes).
  - Back to back (1 per cycle): **three interleaved accumulators**, term i goes to chain i mod 3
    (each chain rounds products and sums to 16 bits); the final MACPW gives
    ((chain c+1 + chain c+2) + chain c), c = chain of the last term: 2400 of 2400 lanes for 8 terms
    (`mact.npy` analysis). MACPZ clears only its own chain, so a fresh sum needs 3 MACPZ in a row.
    Exactly one NOP between gives garbage; 2 NOPs behave like back to back.
  - Speed: back-to-back MACP issues like MUL (about 1.2 cycles per instruction with loop overhead).
  - There is one accumulator: one output place at a time.
- **No 128-bit loads on the MA2450**: `LSU0.LD/LDI/LDO/LDX.128` are rejected by the assembler for
  ma2450 (Myriad X only); a vector load takes both load units (`LD.64.L` + `LD.64.H`). A MAC with a
  fresh weight vector therefore costs 3 load-unit slots (load + lane broadcast `SWZV8`): 1.5 cycles.
  With 8 weight vectors kept in registers and 4 places taking turns on the accumulator (partial sum
  fed back as one more term), about 9 cycles per 64 lane-multiplications instead of 16: at most 1.8x
  on the inner loop, in hand-written assembly.
- **Profile of the real run** (`kit/t_prof.py NET IMG`, monitor `PROF_ON`: each waiting program entry
  stores its loop count, scaled with the whole run's time, 0.65 us per loop): of 280 ms, **190 ms
  waiting for the SHAVEs, 90 ms waiting for DMA**. The "slow 1x1 layers" above were an artefact of
  running layer by layer (no overlap, Pi round trips): in the real run they are not slow. Largest
  SHAVE waits: the four 3x3 head layers 13.3 ms each, the first conv (507) 11.8 ms; largest DMA
  waits: 637 (1x1 768->384, weights) 8.3 ms, then 1-4 ms in many layers.
- The compiled inner loop takes ~98 cycles per input plane (4 places, 64 vector instructions);
  unrolling it by 2 gives ~94: the compiler's scheduling is the limit, not the loop structure.
- **MAC blocks for the kernel** (`host/mkmact3.py` writes `shave/src/mact3.c`, test
  `kit/t_mact3.py`): 4 places take turns on the accumulator; a place's block is its partial sum
  times 1 (MACPZ), then the products of 1 or 2 planes (8 or 16 terms, lane broadcast with
  `LSU0.SWZV8` in the same bundle), the first three MACPZ, the last MACPW. Results equal the model
  (chain t mod 3, 16-bit rounding with flush to zero, ((c+1)+(c+2))+c) for 17- and 9-term blocks,
  3200 of 3200 each, **if the next block waits 7 cycles after a MACPW**; the assembler accepts 5,
  but with 5 or 6 the following blocks are wrong (0 of 2400). Cost: 2 planes = 96 cycles for 4
  places (48 per plane, about 2x the compiled loop), 1 plane = 64.
- **First MAC kernel** (`conv_cell4()` in `shave/src/yolo.c`, blocks in `shave/src/macblock.h`: one
  inline-asm statement per pair of planes, 4 places; the host build uses the chain model): the whole
  network on the chip is **bit-exact** with the new simulation (11,793,496 of 11,793,496 values,
  layer by layer and in one go), same boxes. Whole network 280 -> **266.8 ms** (SHAVE waits 190 ->
  177 ms). Bonus: **more accurate** against onnxruntime (mean relative error per layer 3.2 % ->
  1.3 %, worst layer 6.4 % -> 2.1 %, no layer worse): three interleaved sums collect less
  rounding error.
  - Why only 5 %: `kit/t_mact4.py` (`shave/src/mact4.c`) times the blocks: MAC_PAIR 163 cycles per
    round (2.55 per vector MAC), MAC_ONE 115, an empty asm loop 33. Each asm statement ends with
    a compiler `NOP SYNC`; loads (24 vectors) and their latency come before the first MAC; plus
    C pointer arithmetic. The MAC blocks themselves are 96 cycles of the 163.
  - Seen after some layers (81, 84, 85, 91): SHAVE status bit 0x800, results still exact; meaning
    unknown so far.
- **Assembly loop** (`shave/src/macloop.h`, generated by `host/mkmacloop.py`): one asm statement per
  kernel position runs all pairs of planes, software-pipelined (the next pair's 24 vector loads sit
  in free load-unit slots between the MAC blocks): **100 cycles per pair** (96 MAC + 4), 1.63
  cycles per vector MAC at 16 pairs, about 75 cycles per call. Whole network 266.8 -> **234.7 ms**,
  still bit-exact (11,793,496 values), SHAVE waits 177 -> 144 ms (head 3x3 layers 12.1 -> 9.6 ms
  each); live 2.43 -> 2.63 fps.
  - Pitfall: **the compiler ignores clobbers of integer registers** (it kept its loop counter in
    i2 and a pointer in i6 across the asm; the SHAVE hung). Integer registers must be asm operands
    (`"+r"` variables); vector clobbers are respected.
  - The loads of the last iteration read one pair beyond the data (results unused).
- **DMA waits / planner cost model** (`host/yolox.py`): the 91 ms of DMA waits split up (per
  program entry, `kit/t_prof.py` now also writes `profraw.txt`) as ~36-54 ms overlapped with
  computing (not lost), ~19-23 ms after the SHAVEs in single-buffered layers, ~17.5 ms first fetch
  of each layer, ~14 ms where a transfer outlasts its step. The planner's model was far off
  (estimate 423 ms for a 235 ms run): it assumed 600 MB/s and the old kernel's cycles. Fitted to
  the profile: **~2.6 GB/s, ~1.1 us per DMA order, ~0.08 us per line**; convolution cycles from
  the MAC loop (100 per pair of planes, 80 per kernel position, 200 per cell of 4 places).
  Estimate now 200 ms; the planner picks other tilings: **235 -> 228 ms**, live **2.63 -> 2.87
  fps**, bit-exact with the simulation of the new plan.
  - Partial double buffering: an input that stays the same for a SHAVE's whole run gets one
    buffer, only the others and the output get two. Correct, but almost no gain (227.9 ms): the
    big layers (e.g. 637: 55 KB of 3x3 weights per group of 8 outputs, 88 KB data area per
    SHAVE) do not fit twice in any form; they are limited by memory, not by scheduling.
  - The result depends on the tiling: places at the right end of a row go through the C kernel
    for one place (MUL/ADD, other rounding). A new plan needs a new simulation reference.
- **Shared weights?** `kit/t_shared.py` runs the MAC loop (16 pairs) with the weights in another
  slice (SHAVE 0's data area): one SHAVE 104 cycles per pair, as with its own copy; results
  always correct (the core waits for late loads). But **11 SHAVEs on one copy: 302 cycles per
  pair** (one slice delivers roughly 8 bytes per cycle; 11 x 256 bytes of weights per pair do not
  fit). Small groups are fine: 2 SHAVEs per copy 104.7, 3: 109.6, 4: 113.8 cycles per pair.
  So one shared copy for all is out; pairs of SHAVEs sharing a copy in one of their slices would
  halve weight traffic and weight memory per SHAVE (room for double buffering in the big layers).
- Other candidates: first fetch of a layer during the previous layer (17.5 ms); MAC kernel for the
  single places too (bit-exact independent of tiling).
