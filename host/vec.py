# SPDX-License-Identifier: MIT
"""@package vec
@brief First vector test (shave/src/mac.c): y[i] += x[i] * k on 4x4 floats.

Makes the input data, models the result in float32 on the host, and checks
recordings of the pulse wire bit for bit.

Usage: vec.py RECORDING.edges..
"""

import random
import struct
import sys

## Data address of the test (SHAVE 0's slice).
DATA = 0x70002000


def f32(v):
    """@brief Round a Python float to float32."""
    return struct.unpack("<f", struct.pack("<f", v))[0]


def variant(seed):
    """@brief mkdump.py options for a test with random data (y[16], x[16], k[4])."""
    rng = random.Random(seed)
    values = [f32(rng.uniform(-100, 100)) for _ in range(36)]
    return dict(
        cflags=["-DARG=%#x" % DATA, "-DDATA=%#xu" % DATA],
        code="mac",
        at=0x70000000,
        data=struct.pack("<36f", *values),
        fn=model,
    )


def model(mem, addr):
    """@brief SHAVE model for the emulator: does what mac.c does on @p mem; returns the marker."""
    v = [struct.unpack("<f", struct.pack("<I", mem[addr + 4 * i]))[0] for i in range(36)]
    for i in range(16):
        y = f32(v[i] + f32(v[16 + i] * v[32 + i % 4]))
        mem[addr + 4 * i] = struct.unpack("<I", struct.pack("<f", y))[0]
    return 0x600D


def check(found, data, func=True):
    """@brief Compare the result frame (tag 8) with the model.

    @param found frames from dec.frames()
    @param data  the input data
    @param func  False for the control without function (y must stay)
    """
    print("  blocks", " ".join("%d:%s" % (tag, "ok" if ok else "BAD") for tag, _, ok in found))
    found = {tag: ws for tag, ws, ok in found if ok}
    if 8 not in found or 6 not in found:
        print("  recording damaged, no verdict")
        return
    v = struct.unpack("<36f", data)
    got = struct.unpack("<16f", struct.pack("<16I", *found[8]))
    if func:
        expected = [f32(v[i] + f32(v[16 + i] * v[32 + i % 4])) for i in range(16)]
    else:
        expected = list(v[:16])

    def bits(z):
        return struct.unpack("<I", struct.pack("<f", z))[0]

    same = sum(bits(a) == bits(b) for a, b in zip(got, expected))
    print(
        "  i18 %08x, %d of 16 values bit-exact" % (found[6][12], same),
        "" if func else "(expected: y unchanged)",
    )
    for i in range(4):
        print(
            "   y%d" % i,
            "  ".join(
                "%11.4f (exp %11.4f, %+d ulp)"
                % (
                    got[4 * i + j],
                    expected[4 * i + j],
                    bits(got[4 * i + j]) - bits(expected[4 * i + j]),
                )
                for j in range(4)
            ),
        )


if __name__ == "__main__":
    from dec import frames, read_edges, words

    for path in sys.argv[1:]:
        name = path.split("/")[-1].split(".")[0]
        print(path)
        check(
            frames(words(read_edges(path))),
            variant(2 if name == "mac2" else 1)["data"],
            name != "macnofunc",
        )
