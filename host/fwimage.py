# SPDX-License-Identifier: MIT
"""@package fwimage
@brief Google's firmware image as memory: the segments of private/seg.pkl
(made by mkseg.py), with neighbouring segments joined.
"""

import os
import pickle
import struct

_HERE = os.path.dirname(os.path.abspath(__file__))


def load_segments(path=_HERE + "/../private/seg.pkl"):
    """@brief Segments sorted by address and joined where they touch.

    @return list of [address, bytearray, section label]
    """
    segments = []
    for addr, data, label in sorted(pickle.load(open(path, "rb")), key=lambda x: x[0]):
        if segments and segments[-1][0] + len(segments[-1][1]) == addr:
            segments[-1][1] += data
        else:
            segments.append([addr, bytearray(data), label])
    return segments


## All segments of the image.
SEGMENTS = load_segments()


def read_word(addr):
    """@brief The little-endian word at @p addr, or None outside the image."""
    for start, data, _ in SEGMENTS:
        if start <= addr <= start + len(data) - 4:
            return struct.unpack_from("<I", data, addr - start)[0]
    return None


def read_string(addr):
    """@brief A printable string at @p addr (at least 4 characters), or None."""
    for start, data, _ in SEGMENTS:
        if start <= addr < start + len(data):
            text = bytes(data[addr - start : addr - start + 90]).split(b"\0")[0]
            if len(text) > 3 and all(32 <= c < 127 or c == 10 for c in text):
                return text.decode()
    return None
