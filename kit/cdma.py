# SPDX-License-Identifier: MIT
"""@package cdma
@brief The chip's internal DMA (DDR <-> CMX), as command lists for Chip.script().

4 channels ("agents") at 0x78802000. Transfer orders of 48 bytes must lie
in CMX, 8-byte aligned (layout: struct cdma_order in host/sim.c).
"""

## Controller registers.
BASE = 0x78802000


def init():
    """@brief Commands that make the DMA usable.

    The MSS clocks are needed for the way to the DDR: without them reads
    hang and writes get lost. Interrupts stay off: completion shows in
    +0x108 anyway, and with them on SHAVE 0 got kicked off its code.
    """
    return [
        ("w", 0x30F1003C, 0xFFFFFFFF),  # MSS clocks
        ("w", 0x30F10040, 0xFFFFFFFF),
        ("w", BASE + 0x160, 0x3210),
        ("w", BASE + 0x30, 4),
        ("w", BASE + 0x80, 0),  # interrupts off
    ]


def order(
    src,
    dst,
    n,
    src_width=None,
    src_stride=None,
    dst_width=None,
    dst_stride=None,
    ch=1,
    next_order=0,
):
    """@brief One transfer order (12 words): copy @p n bytes.

    Optional 2D: line width and stride (bytes) of source and destination.
    """
    src_width = src_width or n
    dst_width = dst_width or n
    return [
        next_order,
        0xF80000F5 | (ch + 13) << 12,
        src,
        dst,
        n,
        0,
        src_width,
        src_stride or src_width,
        dst_width,
        dst_stride or dst_width,
        0,
        0,
    ]


def start(ch, first, count=1):
    """@brief Commands that start channel @p ch on a chain of @p count orders at @p first.

    The start register needs one 64-bit store ("d" command). Completion:
    bit 13+ch of BASE+0x108 (channel 3 wraps to bit 0).
    """
    return [
        ("w", BASE + 0x110, 1 << (ch + 13)),  # clear done
        ("w", BASE + 0xF0 + 8 * ch, count - 1),
        ("w", BASE + 0x168, 0),
        ("d", BASE + 0x120 + 8 * ch, first),
    ]
