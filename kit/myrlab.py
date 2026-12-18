# SPDX-License-Identifier: MIT
"""@package myrlab
@brief Low-level access to the Vision Bonnet from the Pi: SPI, chip reset,
chip select and the ready wire. Runs on the kit as root.

Google's driver (aiy-vision) is detached from the SPI device and spidev
attached instead; a reboot brings Google's driver back.

Wires: SPI0 (chip select GPIO 8 driven by hand), chip reset on the GPIO
expander line 504 (AIY_PA09), ready wire on GPIO 13 (chip GPIO 1).

Run as a script, it repeats the very first experiment: does the boot
loader take a new stream after our probe, with and without a reset?
  myrlab.py basic | myrlab.py NAME:SECONDS..
"""

import os
import select
import sys
import time

import spidev

GPIO = "/sys/class/gpio/"
READY, CHIP_SELECT, RESET = 13, 8, 504

# set by setup()
cs = None  # value file of chip select
rst = None  # value file of the reset line
fd = None  # open value file of the ready wire
spi = None  # spidev.SpiDev
ep = None  # epoll on falling edges of the ready wire


def write_file(path, value):
    """@brief Write a value to a sysfs file."""
    open(path, "w").write(str(value))


def export_gpio(n, direction):
    """@brief Export a GPIO and set its direction; returns its sysfs folder."""
    if not [x for x in os.listdir(GPIO) if x == "gpio%d" % n]:
        write_file(GPIO + "export", n)
        time.sleep(0.2)
    for x in os.listdir(GPIO):
        if x == "gpio%d" % n or (n == 504 and x.startswith("AIY_PA09")):
            write_file(GPIO + x + "/direction", direction)
            return GPIO + x
    raise SystemExit("gpio %d not found" % n)


def setup():
    """@brief Take over SPI from Google's driver and set up the wires."""
    global cs, rst, fd, spi, ep
    dev = "/sys/bus/spi/devices/spi0.0/"
    driver = (
        os.path.basename(os.path.realpath(dev + "driver"))
        if os.path.exists(dev + "driver")
        else None
    )
    if driver != "spidev":
        if driver:
            write_file(dev + "driver/unbind", "spi0.0")
        os.system("modprobe spidev")
        write_file(dev + "driver_override", "spidev")
        write_file("/sys/bus/spi/drivers/spidev/bind", "spi0.0")
        time.sleep(0.5)
    cs = export_gpio(CHIP_SELECT, "high") + "/value"
    rst = export_gpio(RESET, "high") + "/value"
    ready = export_gpio(READY, "in")
    write_file(ready + "/edge", "falling")
    fd = os.open(ready + "/value", os.O_RDONLY)
    os.read(fd, 8)
    ep = select.epoll()
    ep.register(fd, select.EPOLLPRI | select.EPOLLET)
    spi = spidev.SpiDev()
    spi.open(0, 0)
    spi.mode = 0
    try:
        spi.no_cs = True
    except Exception as e:
        print("no_cs:", e)
    spi.max_speed_hz = 13800000


def ready_level():
    """@brief Level of the ready wire: "0" or "1"."""
    os.lseek(fd, 0, 0)
    return os.read(fd, 8)[:1].decode()


def watch(seconds, t0, tag, stop=False):
    """@brief Record falling edges of the ready wire for a while.

    @param seconds how long
    @param t0      time base for the printed times
    @param tag     name for the message
    @param stop    stop at the first edge
    @return [(time, level)]
    """
    end = time.time() + seconds
    events = []
    while time.time() < end:
        if ep.poll(max(0, min(0.5, end - time.time()))):
            events.append((round(time.time() - t0, 2), ready_level()))
            if stop:
                break
            if len(events) > 200:
                break
    print(
        "   [%s] ready line now %s, falling edges: %s%s"
        % (tag, ready_level(), events[:8], " +%d" % (len(events) - 8) if len(events) > 8 else ""),
        flush=True,
    )
    return events


def reset():
    """@brief Reset the chip; afterwards the boot ROM waits for a stream."""
    for value, pause in ((1, 0.02), (0, 0.02), (1, 2.0)):
        write_file(rst, value)
        time.sleep(pause)


def send(name):
    """@brief Send a boot stream (a file next to this one, or "google"); returns the time taken."""
    if name != "google":
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), name)
    else:
        path = "/lib/firmware/myriad_fw.mvcmd"
    data = open(path, "rb").read()
    t = time.time()
    write_file(cs, 0)
    spi.writebytes2(data)
    write_file(cs, 1)
    return time.time() - t


def trial(name, probe, wait, hwreset=True):
    """@brief Optional reset, our probe, then Google's firmware: does it still start?

    @return True if Google's firmware signalled "ready"
    """
    t0 = time.time()
    print("== %s" % name, flush=True)
    if hwreset:
        reset()
    n = 0
    while ep.poll(0) and n < 50:
        ready_level()
        n += 1
    print("   idle level", ready_level(), "(edges during reset: %d)" % n)
    if probe:
        send(probe)
        t_probe = time.time()
        watch(wait, t_probe, "after probe")
    since = time.time() - (t_probe if probe else t0)
    while ep.poll(0):
        ready_level()
    took = send("google")
    events = watch(6, time.time(), "after google", True)
    ok = bool(events)
    print(
        "   google sent %.1fs after probe, took %.1fs -> %s"
        % (since, took, "READY" if ok else "no response"),
        flush=True,
    )
    return ok


if __name__ == "__main__":
    setup()
    if sys.argv[1] == "basic":
        a = trial("1 loader check: hw reset + google", None, 0)
        if not a:
            raise SystemExit("loader check failed")
        b = trial(
            "2 counter-check: endless loop, google without hw reset", "probe_forever.mvcmd", 4
        )
        c = trial("3 experiment: self reset, google without hw reset", "probe_reset0.mvcmd", 4)
        d = trial("2b counter-check repeated", "probe_forever.mvcmd", 4)
        e = trial("3b experiment repeated", "probe_reset0.mvcmd", 4)
        print("RESULT loader=%s forever=%s reset=%s forever=%s reset=%s" % (a, b, c, d, e))
    else:
        for arg in sys.argv[2:]:
            probe, seconds = arg.split(":")
            trial("%s wait %s" % (probe, seconds), "probe_%s.mvcmd" % probe, float(seconds))
