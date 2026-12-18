# SPDX-License-Identifier: MIT
"""@package raw2png
@brief Turns a raw IMX219 frame captured by kit/t_cam6.py into a PNG.

The frame is 16 bits per pixel (10 used), the first 2 lines are the sensor's
embedded data. Bayer order BGGR, black level 64. The picture is made at half
size (one pixel per 2x2 Bayer cell) with grey-world white balance.

Usage: raw2png.py RAW PNG [WIDTH HEIGHT]
"""

import sys

import numpy as np
from PIL import Image

## Sensor black level (10 bits).
BLACK = 64


def develop(raw, width, height):
    """@brief Bayer frame -> RGB picture (uint8, half size).
    @param raw    the frame's bytes
    @param width  pixels per line
    @param height lines of picture (without the 2 embedded-data lines)
    """
    frame = np.frombuffer(raw, "<u2")[: width * (height + 2)].reshape(height + 2, width)
    p = np.maximum(frame[2:].astype(float) - BLACK, 0)
    rgb = np.dstack([p[1::2, 1::2], (p[0::2, 1::2] + p[1::2, 0::2]) / 2, p[0::2, 0::2]])
    rgb *= rgb[..., 1].mean() / rgb.reshape(-1, 3).mean(0)
    rgb /= np.percentile(rgb, 99.5)
    return (np.clip(rgb, 0, 1) ** (1 / 2.2) * 255).astype(np.uint8)


def main():
    """@brief Develop the raw frame named on the command line into a PNG."""
    width, height = (int(sys.argv[3]), int(sys.argv[4])) if len(sys.argv) > 4 else (1640, 1232)
    raw = open(sys.argv[1], "rb").read()
    Image.fromarray(develop(raw, width, height)).save(sys.argv[2])


if __name__ == "__main__":
    main()
