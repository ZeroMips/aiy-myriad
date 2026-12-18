# SPDX-License-Identifier: MIT
"""@package myr
@brief Python side of the LEON monitor (leon/monitor.c). Runs on the kit as root.

Chip boots our monitor and then reads and writes chip memory over SPI,
runs command lists and programs, and moves bulk data by DMA. The
protocol is described in leon/monitor.c.
"""

import struct
import time

import myrlab as lab

MAGIC, ACK, NAK = 0x4D594D31, 0x4F4B4159, 0x4E4F4E4F
## Where the monitor leaves the result of a DMA write: {ok, xor}.
RESULT = 0x701DF000


class ChipError(Exception):
    """Something went wrong talking to the chip."""


def xor(values):
    """@brief XOR of all values."""
    x = 0
    for v in values:
        x ^= v
    return x


def xor_bytes(data):
    """@brief XOR of all 32-bit words of @p data; folds one big integer, quick without numpy."""
    n = len(data)
    while n > 4:
        if n % 8:
            data = bytes(data) + bytes(8 - n % 8)
            n = len(data)
        half = n // 2
        data = (
            int.from_bytes(data[:half], "little") ^ int.from_bytes(data[half:], "little")
        ).to_bytes(half, "little")
        n = half
    return int.from_bytes(data, "little")


class Chip:
    """The Myriad running our monitor."""

    ## Bulk transfer speeds (Hz): fetch from and send to the chip.
    fetch_hz = 10000000
    send_hz = 13800000

    def __init__(self, hz=1000000, probe="monitor"):
        """@brief Take over SPI and boot the chip.

        @param hz    SPI speed for requests and replies
        @param probe boot stream probe_PROBE.mvcmd ("monitord" = with DDR set-up)
        """
        lab.setup()
        self.hz = hz
        self.boot(probe)

    def boot(self, probe="monitor"):
        """@brief Reset the chip and send a boot stream."""
        lab.spi.max_speed_hz = 13800000
        lab.reset()
        lab.send("probe_%s.mvcmd" % probe)
        time.sleep(0.05)
        lab.spi.max_speed_hz = self.hz

    def wait_ready(self, want, timeout=1.0):
        """@brief Wait until the ready wire shows @p want ("0" or "1")."""
        end = time.time() + timeout
        while lab.ready_level() != want:
            if time.time() > end:
                raise ChipError("ready wire stays %s" % lab.ready_level())

    def transact(self, request, nwords, timeout=1.0):
        """@brief Send a request and read a reply of @p nwords words.

        Up to 3 stale bytes may come before the reply; it starts at ACK or NAK.
        """
        self.wait_ready("1")
        lab.write_file(lab.cs, 0)
        try:
            lab.spi.writebytes2(struct.pack("<%dI" % len(request), *request))
            self.wait_ready("0", timeout)
            n = 4 * nwords + 4
            reply = bytearray()
            while len(reply) < n:
                reply += bytes(lab.spi.xfer2([0] * min(4096, n - len(reply))))
        finally:
            lab.write_file(lab.cs, 1)
        for k in range(4):
            if struct.unpack_from("<I", reply, k)[0] in (ACK, NAK):
                self.shift = k
                return struct.unpack_from("<%dI" % nwords, reply, k)
        raise ChipError("no reply marker: " + bytes(reply[:16]).hex())

    def write(self, addr, words):
        """@brief Write 32-bit words to chip memory."""
        words = [w & 0xFFFFFFFF for w in words]
        for i in range(0, len(words), 4096):
            part = words[i : i + 4096]
            x = xor(part)
            a = addr + 4 * i
            reply = self.transact(
                [MAGIC, 1, a, len(part), 1 ^ a ^ len(part) ^ MAGIC] + part + [x], 2
            )
            if reply != (ACK, x):
                raise ChipError(
                    "write %08x: reply %s, want %08x" % (a, ["%08x" % k for k in reply], x)
                )

    def read(self, addr, n):
        """@brief Read @p n 32-bit words from chip memory."""
        out = []
        for i in range(0, n, 4096):
            k = min(4096, n - i)
            a = addr + 4 * i
            reply = self.transact([MAGIC, 2, a, k, 2 ^ a ^ k ^ MAGIC], k + 2)
            if reply[0] != ACK or xor(reply[1:-1]) != reply[-1]:
                raise ChipError("read %08x: start %s" % (a, ["%08x" % q for q in reply[:4]]))
            out += reply[1:-1]
        return out

    def peek(self, addr):
        """@brief Read one word."""
        return self.read(addr, 1)[0]

    def poke(self, addr, value):
        """@brief Write one word."""
        self.write(addr, [value])

    def script(self, cmds, loops=3000000, timeout=10.0):
        """@brief Run a command list on the chip (operation 4).

        @param cmds    ("w", addr, value) write, ("=", addr, value) wait until
                       equal, ("&", addr, mask) wait until any bit of mask is set,
                       ("r", addr) read, ("d", addr, value) 64-bit write
        @param loops   loop limit of each wait
        @param timeout seconds for the whole list
        @return the values read
        """
        kinds = {"w": 0, "=": 1, "r": 2, "d": 3, "&": 4}
        words = []
        for c in cmds:
            words += [kinds[c[0]], c[1], (c[2] if len(c) > 2 else 0) & 0xFFFFFFFF]
        n = len(cmds)
        nread = sum(c[0] == "r" for c in cmds)
        reply = self.transact(
            [MAGIC, 4, loops, n, 4 ^ loops ^ n ^ MAGIC] + words + [xor(words)], nread + 3, timeout
        )
        if reply[0] != ACK or xor(reply[1:-1]) != reply[-1]:
            raise ChipError("script: reply " + " ".join("%08x" % k for k in reply[:4]))
        if reply[1]:
            failed = (reply[1] - 1) // 12
            raise ChipError("script: wait timed out at command %d: %s" % (failed, cmds[failed]))
        return list(reply[2:-1])

    def prog(self, addr, n, timeout=20.0):
        """@brief Run @p n program entries at @p addr (operation 7).

        @return 0 when all ran, else the number of the entry that failed (from 1)
        """
        reply = self.transact([MAGIC, 7, addr, n, 7 ^ addr ^ n ^ MAGIC], 3, timeout)
        if reply[0] != ACK or reply[1] != reply[2]:
            raise ChipError("prog: reply " + str(reply))
        return reply[1]

    # Bulk transfers by DMA; the header goes at the request speed self.hz,
    # the data at send_hz / fetch_hz.

    def send(self, addr, data):
        """@brief Bytes to chip memory (length a multiple of 4)."""
        data = bytes(data)
        n = len(data) // 4
        assert len(data) % 4 == 0
        self.wait_ready("1")
        lab.write_file(lab.cs, 0)
        try:
            lab.spi.max_speed_hz = self.hz
            lab.spi.writebytes2(struct.pack("<5I", MAGIC, 5, addr, n, 5 ^ addr ^ n ^ MAGIC))
            self.wait_ready("0")
            lab.spi.max_speed_hz = self.send_hz
            lab.spi.writebytes2(data)
        finally:
            lab.write_file(lab.cs, 1)
            lab.spi.max_speed_hz = self.hz
        self.wait_ready("1", 3.0)
        ok, x = self.read(RESULT, 2)
        if ok != 1 or x != xor_bytes(data):
            raise ChipError(
                "send %08x: ok %d, sum %08x, want %08x" % (addr, ok, x, xor_bytes(data))
            )

    def fetch(self, addr, n):
        """@brief @p n bytes (a multiple of 4) from chip memory."""
        self.wait_ready("1")
        lab.write_file(lab.cs, 0)
        reply = bytearray()
        want = n + 12
        nwords = n // 4
        assert n % 4 == 0
        try:
            lab.spi.max_speed_hz = self.hz
            lab.spi.writebytes2(
                struct.pack("<5I", MAGIC, 6, addr, nwords, 6 ^ addr ^ nwords ^ MAGIC)
            )
            self.wait_ready("0")
            lab.spi.max_speed_hz = self.fetch_hz
            while len(reply) < want:
                reply += bytes(lab.spi.readbytes(min(4096, want - len(reply))))
        finally:
            lab.write_file(lab.cs, 1)
            lab.spi.max_speed_hz = self.hz
        for k in range(4):
            if struct.unpack_from("<I", reply, k)[0] == ACK:
                break
        else:
            raise ChipError("fetch: no reply marker " + bytes(reply[:16]).hex())
        data = bytes(reply[k + 4 : k + 4 + n])
        (x,) = struct.unpack_from("<I", reply, k + 4 + n)
        if x != xor_bytes(data):
            raise ChipError("fetch %08x: sum %08x, want %08x" % (addr, x, xor_bytes(data)))
        return data

    def clock(self, mhz):
        """@brief Set the system clock (LEON, SHAVEs, SPI block) through PLL 0.

        From the 12 MHz crystal: 12 * 2 (F+1) / ((R+1) * 2^OD), VCO 800-1600 MHz.
        Google runs the chip at 600 MHz. Also picks bulk speeds that work there.

        @return the clock now set, in MHz
        """
        od = 0
        while mhz << od < 800:
            od += 1
        vco = mhz << od
        assert 800 <= vco <= 1600 and mhz <= 600 and vco % 24 == 0, "not possible: %d" % mhz
        cpr = 0x10F00000
        bypass = self.peek(cpr + 0x34)
        self.script(
            [
                ("w", cpr + 0x34, bypass | 1),  # PLL 0 bypassed
                ("w", cpr + 0x50, (vco // 24 - 1) << 11 | od << 4),
                ("r", cpr + 0x54),
                ("=", cpr + 0x54, 0xB),  # locked
                ("w", cpr + 0x34, bypass & ~1),
            ],
            loops=2000000,
        )
        v = self.peek(cpr + 0x50)
        self.mhz = 12 * 2 * ((v >> 11 & 127) + 1) / ((v >> 6 & 31) + 1) / (1 << (v >> 4 & 3))
        self.send_hz, self.fetch_hz = (
            (32000000, 16000000) if self.mhz >= 590 else (13800000, 10000000)
        )
        return self.mhz
