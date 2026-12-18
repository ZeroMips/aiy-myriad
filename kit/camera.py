# SPDX-License-Identifier: MIT
"""@package camera
@brief The Pi camera (IMX219) into DDR: MIPI receiver 0 -> CIF0 -> memory.

All values come from Google's firmware, run in host/lemu.py (see the README,
"Camera input"). The Pi sets the sensor up and starts it (raspistill); the
Myriad only receives. CIF0 then writes every frame into the same buffer.
"""

from myr import ChipError

MIPI, CIF = 0x30C00000, 0x30FA0000
## State of the monitor's camera service (leon/monitor.c cam_poll()).
CAM = 0x701DE000
CAM_ON, CAM_LINES, CAM_SEEN, CAM_WRITING = CAM, CAM + 4, CAM + 8, CAM + 0xC
CAM_GRAB, CAM_FRAMES = CAM + 0x1C, CAM + 0x20
CAM_MODE, CAM_SWITCHES, CAM_SKIPPED = CAM + 0x30, CAM + 0x38, CAM + 0x44
GRAB_WANTED, GRAB_DONE = 1, 3
## Frame buffers for the full-size mode (16 MB each), above the network's blob.
FULL_BUFS = (0x85000000, 0x86000000)
## Sensor mode the Pi's raspistill uses for its preview: 1640 x 1232, RAW10.
WIDTH, HEIGHT, EMBEDDED = 1640, 1232, 2
## Sensor modes the monitor follows: (width, height); the first is the one raspistill -md 4 uses.
MODES = ((WIDTH, HEIGHT), (3280, 2464))


def start(chip, buf, width=WIDTH, height=HEIGHT, hsfreq=0x14):
    """@brief Switch the camera path on and start writing frames to @p buf.

    The CIF writes [height + EMBEDDED][width] 16-bit pixels (10 used), the
    sensor's embedded data lines first.

    @param chip   the Chip
    @param buf    DDR address of the frame buffer
    @param width  pixels per line
    @param height picture lines
    @param hsfreq D-PHY frequency range: 0x14 for 912 Mbit/s per lane, 0x4A for 373
    """
    lines = height + EMBEDDED
    size = width * 2 * lines
    m = MIPI
    clocks = [
        # clock domains (SHAVE clocks of kit/shaves.py kept), MSS and SIPP on, resets released
        ("w", 0x10F00008, 0xE005804E),
        ("w", 0x10F0000C, 0xC0),
        ("w", 0x30F10044, 0xFFFFFFFF),
        ("w", 0x30F10040, 0xFFFFFFFF),
        ("w", 0x30C10044, 0xFFFFFFFF),
        ("w", 0x30C10040, 0xFFFFFFFF),
        # aux clocks (0x10F00070 + 4 * bit = source << 28 | num << 16 | den): CIF0 (7), LCD (9),
        # MEDIA (19) source 6 at 1/1; MIPI_ECFG, MIPI_CFG (22, 23) source 6 at 1/12
        ("w", 0x10F0008C, 0x60010001),
        ("w", 0x10F00094, 0x60010001),
        ("w", 0x10F000BC, 0x60010001),
        ("w", 0x10F000C8, 0x6001000C),
        ("w", 0x10F000CC, 0x6001000C),
    ]
    receiver = [
        # D-PHY 0 test interface: +0x230 clear, +0x234 clock, +0x238 enable, +0x240 data
        ("w", m + 0x230, 1),
        ("w", m + 0x230, 0),
        ("w", m + 0x234, 1),
        ("w", m + 0x238, 1),
        ("w", m + 0x240, 0),
        ("w", m + 0x238, 0),
        ("w", m + 0x234, 0),
        ("w", m + 0x200, 0x00000001),
        ("w", m + 0x200, 0x00010001),
        ("w", m + 0x200, 0x01010101),
        ("w", m + 0x234, 1),
        ("w", m + 0x238, 1),
        ("w", m + 0x240, 0x44),
        ("w", m + 0x238, 0),
        ("w", m + 0x234, 0),
        ("w", m + 0x240, hsfreq),
        ("w", m + 0x238, 1),
        ("w", m + 0x238, 0),
        # controller 0: 2 lanes, RAW10
        ("w", m + 0x300, 0x0F3F0015),
        ("w", m + 0x334, 8),
        ("w", m + 0x3A0, 0x800),
        # receiver 0 -> CIF
        ("w", 0x30C10000, 1),
        ("w", 0x30C10004, 1),
        ("w", 0x30C1000C, 0),
    ]
    cif = [
        ("w", CIF + 0x174, 0),
        ("w", CIF + 0x178, width - 1),
        ("w", CIF + 0x17C, 0),
        ("w", CIF + 0x184, 0),
        ("w", CIF + 0x188, lines - 1),
        ("w", CIF + 0x18C, 0),
        ("w", CIF + 0x14, 0x100),
        ("w", CIF + 0x10, 1),
        ("w", CIF + 0xD4, 0),
        ("w", CIF + 0xD8, 0x1A),  # RAW10 input
        ("w", CIF + 0x2C, 0),
        ("w", CIF + 0x30, 0),
        ("w", CIF + 0x34, width - 1),
        ("w", CIF + 0x38, lines - 1),
        ("w", CIF + 0xE4, buf),
        ("w", CIF + 0xF0, buf),
        ("w", CIF + 0x100, size),
        ("w", CIF + 0x104, size),
        ("w", CIF + 0xEC, 2 * width),
        ("w", CIF + 0xE8, 2 * width),
        ("w", CIF + 0xE0, 0x600),
        ("w", CIF + 0x18, width - 1),
        ("w", CIF + 0x1C, lines - 1),
        ("w", CIF, 0x100001),
        # start: clear status, DMA on
        ("w", CIF + 0xC, 0xFFFFF),
        ("w", CIF + 0xE0, 0x601),
        ("w", CIF, 0x100001),
    ]
    chip.script(clocks)
    chip.poke(0x10F000F0, chip.peek(0x10F000F0) | 1 << 7 | 1 << 9 | 1 << 19 | 1 << 22 | 1 << 23)
    # reset pulses on the MIPI blocks (SIPP domain bits 18..24) and the media subsystem (CIF, LCD):
    # a sensor that stopped in the middle of a frame leaves them stuck. The MSS reset clears the
    # clock set-up, so that is done again afterwards (kit/t_cam9.py, kit/t_cam10.py).
    chip.script(
        [
            ("w", 0x30C10040, 0xFFFFFFFF & ~(0x7F << 18)),
            ("w", 0x30C10040, 0xFFFFFFFF),
            ("w", 0x30F10040, 0),
            ("w", 0x30F10040, 0xFFFFFFFF),
        ]
        + clocks
    )
    chip.script(receiver + cif)


def dphy_test(phy, code, data=None):
    """@brief Commands that write D-PHY test register @p code (and @p data) through
    the test interface (+0x234 clock, +0x238 enable, +0x240 data) of the D-PHYs in
    mask @p phy."""
    m = MIPI
    cmds = [
        ("w", m + 0x234, phy),
        ("w", m + 0x238, phy),
        ("w", m + 0x240, code),
        ("w", m + 0x238, 0),
        ("w", m + 0x234, 0),
    ]
    if data is not None:
        cmds += [("w", m + 0x240, data), ("w", m + 0x238, phy), ("w", m + 0x238, 0)]
    return cmds


def lcd_frame(buf, width=WIDTH, height=HEIGHT):
    """@brief Commands that send one frame from @p buf through the LCD controller
    (it stops after each frame; Google restarts it from the CIF's frame interrupt,
    0x8006a950: layer off, +8 = 8, layer with the buffer, start)."""
    lcd = 0x30FC0000
    size = width * 2 * height
    return [
        # layer off, then on with the buffer (0x80403ef8)
        ("w", lcd + 0x45C, 0),
        ("w", lcd + 8, 8),
        ("w", lcd + 0x460, buf),
        ("w", lcd + 0x464, buf),
        ("w", lcd + 0x468, size),
        ("w", lcd + 0x46C, size),
        ("w", lcd + 0x474, 2 * width),
        ("w", lcd + 0x478, 2 * width),
        ("w", lcd + 0x45C, 0x601),
        # start (0x80403ea4)
        ("w", lcd + 0x30, 0),
        ("w", lcd + 0x34, 0),
        ("w", lcd + 0x2000, 0x40004),
        ("w", lcd, 0x8EC46),
        ("w", lcd + 0x2044, 1),
    ]


def tx_controller(width, height):
    """@brief (address, value) writes that set up MIPI TX controller 3: 2 lanes, RAW10
    lines (data type 0x2B, 2 * width bytes in memory, @p height lines), one line of
    embedded data (type 0x12)."""
    m = MIPI
    return [
        (m + 0x600, 0x0F3F0017),
        (m + 0x17C, 0x4074),
        (m + 0x604, 6),
        (m + 0x608, 0x2B << 16 | 2 * width),
        (m + 0x60C, height),
        (m + 0x610, 0x12 << 16 | 2 * width),
        (m + 0x614, 1),
        (m + 0x618, 0),
        (m + 0x61C, 0),
        (m + 0x620, 0),
        (m + 0x624, 0),
    ]


def lcd_timing(width, height):
    """@brief (address, value) writes of the LCD controller's timing (Google's 0x80403de8:
    widths and porches minus one) and output format (0x80403ed0)."""
    lcd = 0x30FC0000
    return [
        (lcd + 0x2004, 0x27),
        (lcd + 0x2008, 0x3E8),
        (lcd + 0x200C, width - 1),
        (lcd + 0x2010, 0),
        (lcd + 0x2014, 0x13),
        (lcd + 0x2018, 0xA),
        (lcd + 0x201C, height - 1),
        (lcd + 0x2020, 0xA),
        (lcd + 0x2024, 0),
        (lcd + 0x2028, 0),
        (lcd + 0x2030, 0x13),
        (lcd + 0x202C, 0xA),
        (lcd + 0x2034, height - 1),
        (lcd + 0x2038, 9),
        (lcd + 0x203C, 0xA),
        (lcd + 0x2040, 0xA),
        (lcd + 0x20, width - 1),
        (lcd + 0x24, height - 1),
        (lcd + 0x40C, width - 1),
        (lcd + 0x410, height - 1),
        (lcd + 0x404, 0),
        (lcd + 0x408, 0),
        (lcd + 0x400, 0x04009200),
    ]


def output_registers(chip):
    """@brief The registers output_setup() changes bits of: {address: value now}."""
    regs = (MIPI + 0x200, 0x10F000F0, 0x30C10000)
    return dict(zip(regs, chip.script([("r", r) for r in regs])))


def output_setup(regs, width=WIDTH, height=HEIGHT):
    """@brief Commands that set up the way to the Pi: LCD controller -> MIPI TX
    controller 3 (D-PHY 2), 2 lanes at 912 Mbit/s, as Google's passthrough driver,
    for frames of @p width x @p height.

    Values from host/txinit.py (Google's functions in host/lemu.py). The whole set-up
    is needed for a new frame size: rewriting the controller and LCD registers alone
    gives the Pi no usable frames (kit/t_cam17.py -regs).

    @param regs   output_registers(): bits of these registers are kept
    @param width  pixels per line
    @param height lines per frame
    @return ("w", address, value) and ("&", address, mask) commands, see Chip.script()
    """
    m = MIPI
    phy = 4  # D-PHY 2
    cmds = [
        # aux clock bit 12 (MIPI TX / LCD pixel clock?) config: source 2 at 1/1; enabled below
        ("w", 0x10F000A0, 0x20010001),
        # D-PHY 2: clear pulse, PHY control, frequency range 912 Mbit/s
        ("w", m + 0x230, phy),
        ("w", m + 0x230, 0),
    ]
    cmds += dphy_test(phy, 0)
    ctrl = regs[m + 0x200]  # PHY control: the receiver's D-PHY 0 bits stay
    cmds += [
        ("w", m + 0x200, ctrl | 0x00000004),
        ("w", m + 0x200, ctrl | 0x00040004),
        ("w", m + 0x200, ctrl | 0x04040404),
    ]
    cmds += dphy_test(phy, 0x44, 0x14)
    # controller 3: 2 lanes, RAW10 lines (data type 0x2B, 2 * width bytes in memory, height
    # lines), one line of embedded data (type 0x12)
    cmds += [("w", a, v) for a, v in tx_controller(width, height)]
    # D-PHY 2 PLL for 912 Mbit/s from a 12 MHz reference (Google's 0x804041a0), then wait for lock
    cmds += dphy_test(phy, 0x44, 0x14)
    cmds += dphy_test(phy, 0x17, 0x00)
    cmds += dphy_test(phy, 0x19, 0x30)
    cmds += dphy_test(phy, 0x18, 0x0B)
    cmds += dphy_test(phy, 0x18, 0x82)
    cmds += [("w", 0x10F000F0, regs[0x10F000F0] | 1 << 12), ("&", m + 0x260, 4)]
    # route: LCD -> TX 3 (Google's 0x80404dec(3, 3))
    cmds += [("w", 0x30C10000, regs[0x30C10000] | 0x808), ("w", 0x30C10008, 8)]
    return cmds + [("w", a, v) for a, v in lcd_timing(width, height)]


def start_output(chip, buf, width=WIDTH, height=HEIGHT):
    """@brief Send the frames in @p buf on to the Pi (output_setup()), and start the LCD
    with @p buf. Call after start()."""
    chip.script(output_setup(output_registers(chip), width, height) + lcd_frame(buf, width, height))


def mode_block(width, height, bufs, regs=None):
    """@brief A mode block for the monitor's cam_switch() (leon/monitor.c): line length,
    sizes, buffers and the register writes that switch the CIF (window, DMA size) and, given
    @p regs (output_registers()), the whole output (output_setup(), applied at the first frame
    of the mode) to @p width x @p height.
    The values are those of start() and start_output()."""
    lines = height + EMBEDDED
    cif = [
        (CIF + 0x178, width - 1),
        (CIF + 0x188, lines - 1),
        (CIF + 0x34, width - 1),
        (CIF + 0x38, lines - 1),
        (CIF + 0x100, width * 2 * lines),
        (CIF + 0x104, width * 2 * lines),
        (CIF + 0xEC, 2 * width),
        (CIF + 0xE8, 2 * width),
        (CIF + 0x18, width - 1),
        (CIF + 0x1C, lines - 1),
    ]
    output_writes = []
    if regs is not None:
        # as Google on a mode change (0x8006aa4c): the whole way to the Pi set up again; a wait
        # ("&": until any bit of the mask is set) is marked by bit 0 of the address
        output_writes = [(a | (c == "&"), v) for c, a, v in output_setup(regs, width, height)]
    words = [width * 10 // 8, lines, width * 2 * height, 2 * width, bufs[0], bufs[1]]
    words += [len(cif), len(output_writes)]
    return words + [v for w in cif + output_writes for v in w]


def lines_seen(chip):
    """@brief The CIF's line counter (+0x20): changes while frames arrive."""
    return chip.peek(CIF + 0x20)


def next_frame(chip, buf, lines=0, show=None):
    """@brief Re-arm the CIF's DMA for one more frame into @p buf.

    After a frame the DMA stops; Google re-arms it in the frame interrupt
    (0x8006acdc calls 0x80400968): DMA off, +0xDC = 1, address, DMA on.
    Re-armed in the middle of a sensor frame, the DMA would start with
    whatever line comes next, so this first waits on the chip for the
    vertical blanking: +0x28 holds 0xFFFF0000 | the sensor's current line
    and stays at the last line (about 8 ms) until the next frame starts.
    Other CIF registers: +0x20 counts frames, +0x108 counts down the bytes
    the DMA still has to write, +0xE0 bit 1 = DMA busy, status +0x04 bit 2
    = DMA finished (what Google's interrupt checks).

    @param chip  the Chip
    @param buf   where the next frame goes
    @param lines lines per frame including embedded data (default HEIGHT + EMBEDDED)
    @param show also send this buffer (the frame just finished) to the Pi
                through the LCD, see start_output()
    @return False if no frame ended (about 0.1 s): the sensor has stopped
    """

    rearm = [
        ("w", CIF + 0xE0, 0x600),
        ("w", CIF + 0xDC, 1),
        ("w", CIF + 0xE4, buf),
        ("w", CIF + 0xF0, buf),
        ("w", CIF + 0xC, 0xFFFFF),
        ("w", CIF + 0xE0, 0x601),
    ]
    if show is not None:
        rearm += lcd_frame(show)
    # wait for the end of the next frame (the counter goes up at its last line), then for
    # the blanking: so each call re-arms once, even if called again within one blanking
    frame = chip.peek(CIF + 0x20)
    try:
        chip.script(
            [
                ("=", CIF + 0x20, frame + 1),
                ("=", CIF + 0x28, 0xFFFF0000 | (lines or HEIGHT + EMBEDDED)),
            ]
            + rearm
        )
        return True
    except ChipError:
        return False  # no frames: the sensor has stopped


class Sensor:
    """The camera, run by the Pi's raspistill, with its frames passed on to the Pi.

    raspistill (-md 4: 1640 x 1232) starts the IMX219 and keeps it streaming;
    the CIF writes the frames alternately into two buffers and each finished
    frame is sent on to the Pi through the LCD and MIPI TX 3 (start_output()),
    so the Pi's preview, exposure and white balance work. Without the output
    the Pi gets no frames, reports "No data received from sensor" after 10 to
    20 s and the sensor stops; restart() then sets everything up again and
    starts a new raspistill (about 4 s).

    With three buffers the monitor serves the camera itself (cam_poll() in
    leon/monitor.c): it re-arms the CIF and passes on every frame, also while
    the network runs, and writes a frame into the first buffer when asked
    (request(), wait()). It also follows the sensor into the full-size mode
    (MODES) when the Pi takes a full-size photo, and back; frames for the
    host come only from the preview mode. With two, the host re-arms after each frame (next()),
    so the Pi gets only the frames the host waits for.
    """

    def __init__(self, chip, bufs, options=(), output=True):
        """@brief Start raspistill and wait for frames.
        @param chip    the Chip
        @param bufs    two frame buffers (addresses in DDR), or three for the
                       monitor's camera service: frames for the host go into the first
        @param options more raspistill options (e.g. fixed exposure -ss 30000 -ag 4); without
                       -md, mode 4 (1640 x 1232) is used
        @param output  pass the frames on to the Pi
        """
        self.chip, self.bufs, self.options, self.output = chip, list(bufs), list(options), output
        self.on_chip = len(self.bufs) == 3
        self.proc = None
        self.writing = self.bufs[0]
        self.restarts = -1
        self.restart()

    def restart(self, tries=4):
        """@brief (Re)start raspistill, wait until frames come.

        Right after the previous raspistill has ended, a new one does not
        start the sensor (the receiver sees no packets: kit/t_cam11.py); after
        a pause of a few seconds it does. So: pause, try, and try again.
        """
        import subprocess
        import time

        for attempt in range(tries):
            if self.proc or attempt:
                self.stop()
                time.sleep(3)
            self.chip.poke(CAM_ON, 0)
            # the camera service writes frames for the host only into buffer 0 when asked
            self.writing = self.bufs[1] if self.on_chip else self.bufs[0]
            start(self.chip, self.writing)  # with reset pulses: the receiver may be stuck
            if self.output:
                start_output(self.chip, self.bufs[-1])
            if self.on_chip:
                regs = output_registers(self.chip) if self.output else None
                blocks = [
                    mode_block(w, h, b, regs)
                    for (w, h), b in zip(MODES, (self.bufs[1:], FULL_BUFS))
                ]
                cmds = [
                    ("w", CAM + 0x100 + 0x600 * m + 4 * k, v)
                    for m, block in enumerate(blocks)
                    for k, v in enumerate(block)
                ]
                state = [HEIGHT + EMBEDDED, self.chip.peek(CIF + 0x20), self.writing] + self.bufs
                state += [
                    0,
                    0,
                    WIDTH * 2 * HEIGHT,
                    WIDTH * 2,
                    int(self.output),
                    0,
                    len(blocks),
                    0,
                    0,
                    0,
                    0,
                ]
                self.chip.script(cmds)
                # the monitor runs a script without serving the camera in between; on goes last
                self.chip.script(
                    [("w", CAM + 4 + 4 * i, v) for i, v in enumerate(state)] + [("w", CAM_ON, 1)]
                )
            self.proc = subprocess.Popen(
                ["raspistill", "-n", "-t", "0"]
                + ([] if "-md" in self.options else ["-md", "4"])
                + self.options,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if self.on_chip:
                t = time.time()
                while time.time() - t < 4 and self.chip.peek(CAM_FRAMES) < 2:
                    time.sleep(0.05)
                if self.chip.peek(CAM_FRAMES) >= 2:
                    break
            elif self.next(restart=False):
                break
        else:
            self.stop()  # else raspistill keeps the camera and the next one exits at once
            raise RuntimeError("no frames from the sensor")
        self.restarts += 1

    def next(self, restart=True):
        """@brief Wait for the frame being written to finish; the CIF goes on in the other
        buffer and the finished frame goes to the Pi.

        @return the finished frame's buffer, or None if the sensor had stopped (restarted then)
        """
        import time

        done = self.writing
        other = self.bufs[1] if done == self.bufs[0] else self.bufs[0]
        t = time.time()
        while not next_frame(self.chip, other, show=done if self.output else None):
            if time.time() - t > (2 if restart else 4):
                if restart:
                    self.restart()
                return None
        self.writing = other
        return done

    def request(self):
        """@brief Ask the monitor for a frame in buffer 0 (the one after the current)."""
        self.chip.poke(CAM_GRAB, GRAB_WANTED)

    def wait(self):
        """@brief Wait until the requested frame is in buffer 0.

        @return False if the sensor had stopped (restarted then; request again)
        """
        import time

        t = time.time()
        while time.time() - t < 2:
            try:
                self.chip.script([("=", CAM_GRAB, GRAB_DONE)])
                return True
            except ChipError:
                pass
        self.restart()
        return False

    def grab(self):
        """@brief request() and wait(): a fresh frame in buffer 0.

        @return False if the sensor had to be restarted on the way
        """
        self.request()
        return self.wait()

    def frames(self):
        """@brief Frames the monitor has passed on so far (since the last restart)."""
        return self.chip.peek(CAM_FRAMES)

    def switches(self):
        """@brief Sensor mode switches the monitor has followed (since the last restart)."""
        return self.chip.peek(CAM_SWITCHES)

    def frame_in(self, buf):
        """@brief Wait until a whole frame is in @p buf (one of the two); returns False
        if the sensor had to be restarted on the way."""
        for _ in range(3):
            got = self.next()
            if got is None:
                return False
            if got == buf:
                return True
        return False

    def stop(self):
        """@brief Stop raspistill (the sensor stops too)."""
        if self.on_chip:
            self.chip.poke(CAM_ON, 0)
        if self.proc:
            import subprocess

            self.proc.terminate()
            try:
                self.proc.wait(3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
            self.proc = None
