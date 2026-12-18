# SPDX-License-Identifier: MIT
"""@package mkprobe
@brief Boot streams for the Myriad 2 boot ROM, and the first probe programs.

A boot stream ("mvcmd" file) is what the Pi sends over SPI after a reset.
It starts with the magic "MA2x", followed by records:
- 0xa8 label: 3-byte length, text (ignored by the ROM)
- 0x9a write: 32-bit address, 32-bit value
- 0x8a load: 32-bit address, 16-bit word count, words
- 0xba call: 32-bit address of a function to run while loading
- 0xa4 execute: 32-bit address, 1 flag byte; ends the stream

Run as a script, it writes the first probe programs (endless loop, self
reset, delay then reset) to the current folder.
"""

import struct

## Where the LEON program is loaded and started.
LEON_ADDR = 0x70180000
## Writing 0 here resets the whole chip.
CPR_RESET = 0x10F00020


def probe_words(loops, reset=True):
    """@brief SPARC words of a tiny probe: optional delay, optional chip reset, then stop.

    @param loops number of delay loop turns (0: no delay)
    @param reset True: reset the chip after the delay
    @return list of 32-bit instruction words
    """
    words = []
    if loops:
        words += [
            0x03000000 | (loops >> 10),  # sethi %hi(loops), %g1
            0x82106000 | (loops & 0x3FF),  # or %g1, %lo(loops), %g1
            0x82A06001,  # 1: subcc %g1, 1, %g1
            0x12BFFFFF,  # bne 1b
            0x01000000,  # nop
        ]
    if reset:
        words += [
            0x05000000 | (CPR_RESET >> 10),  # sethi %hi(CPR_RESET), %g2
            0x8410A000 | (CPR_RESET & 0x3FF),  # or %g2, %lo(CPR_RESET), %g2
            0xC0208000,  # st %g0, [%g2]
        ]
    return words + [0x10800000, 0x01000000]  # 2: ba 2b; nop


def stream(words, addr=LEON_ADDR):
    """@brief Boot stream that loads @p words at @p addr and starts them.

    @param words 32-bit LEON instruction words (written little endian)
    @param addr load and start address
    @return the stream as bytes
    """

    def label(text):
        return bytes([0xA8]) + (len(text) + 2).to_bytes(3, "little") + text.encode() + b"\0"

    out = bytearray(b"MA2x") + label("probe")
    # the same two register writes as at the start of Google's stream
    for reg in (0x20FC0028, 0x20FC0030):
        out += b"\x9a" + struct.pack("<II", reg, 0x11111111)
    while (len(out) + 7) % 4:
        out += b"\0"
    out += b"\x8a" + struct.pack("<IH", addr, len(words))
    out += struct.pack("<%dI" % len(words), *words)
    while (len(out) + 6) % 8:
        out += b"\0"
    return bytes(out + b"\xa4" + struct.pack("<IB", addr, 0))


## The first probes: name -> instruction words.
PROBES = {
    "forever": probe_words(0, False),
    "reset0": probe_words(0),
    "loop26": probe_words(1 << 26),
    "loop28": probe_words(1 << 28),
}

if __name__ == "__main__":
    import capstone

    md = capstone.Cs(capstone.CS_ARCH_SPARC, capstone.CS_MODE_BIG_ENDIAN)
    for name, words in PROBES.items():
        data = stream(words)
        open("probe_%s.mvcmd" % name, "wb").write(data)
        print("##", name, len(data), "bytes")
        code = struct.pack(">%dI" % len(words), *words)
        insns = list(md.disasm(code, LEON_ADDR))
        assert len(insns) == len(words)
        for i in insns:
            print("  %08x %s %s" % (i.address, i.mnemonic, i.op_str))
