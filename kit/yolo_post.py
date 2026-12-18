# SPDX-License-Identifier: MIT
"""@package yolo_post
@brief Boxes from the raw YOLOX outputs, in plain Python (no numpy on the kit).

Each detection head (strides 8, 16, 32) has a conv with 4 box + 1 object
channels and one with 80 class channels, stored as planes of 8 channels in
16-bit floats (see host/yolox.py).
"""

import math
import struct

COCO = (
    "person bicycle car motorcycle airplane bus train truck boat traffic_light fire_hydrant stop_sign "
    "parking_meter bench bird cat dog horse sheep cow elephant bear zebra giraffe backpack umbrella "
    "handbag tie suitcase frisbee skis snowboard sports_ball kite baseball_bat baseball_glove skateboard "
    "surfboard tennis_racket bottle wine_glass cup fork knife spoon bowl banana apple sandwich orange "
    "broccoli carrot hot_dog pizza donut cake chair couch potted_plant bed dining_table toilet tv laptop "
    "mouse remote keyboard cell_phone microwave oven toaster sink refrigerator book clock vase scissors "
    "teddy_bear hair_drier toothbrush"
).split()


def sigmoid(x):
    """@brief Sigmoid, safe for large inputs."""
    return 1 / (1 + math.exp(-max(-30, min(30, x))))


def boxes(heads, threshold=0.3, iou=0.45):
    """@brief Decode boxes and remove overlaps.

    @param heads list of (stride, w, h, obj(i), box(i), cls(i)[, prefetch(cells)]), see
                 heads(): obj(i) the object logit of cell i, box(i) its 4+ box values
                 (x y w h ...), cls(i) its 80 class logits; prefetch, if there, is
                 called first with all cells whose object score passes
    @param threshold lowest object and class score
    @param iou       overlap above which the weaker box is dropped
    @return [(score, class, x0, y0, x1, y1)] in pixels of the 416x416 input
    """
    found = []
    for stride, w, h, obj, box, cls, *prefetch in heads:
        cells = [i for i in range(w * h) if sigmoid(obj(i)) >= threshold]
        if prefetch:
            prefetch[0](cells)
        for i in cells:
            o = sigmoid(obj(i))
            v = cls(i)
            k = max(range(80), key=v.__getitem__)
            score = o * sigmoid(v[k])
            if score < threshold:
                continue
            b = box(i)
            x = (b[0] + i % w) * stride
            y = (b[1] + i // w) * stride
            bw = math.exp(min(b[2], 10)) * stride
            bh = math.exp(min(b[3], 10)) * stride
            found.append((score, k, x - bw / 2, y - bh / 2, x + bw / 2, y + bh / 2))
    return nms(found, iou)


def decoded(dec, words, iou=0.45):
    """@brief Boxes from the rows the LEON wrote (decode_heads() in leon/monitor.c).

    The same steps as boxes(), on the few cells the LEON let through, so the
    result is the same as boxes() on the whole heads.

    @param dec   meta["dec"] of host/yolox.py
    @param words the rows: 4 words per row (read from dec["out"] + 4; the
                 number of rows is at dec["out"])
    @param iou   overlap above which the weaker box is dropped
    @return [(score, class, x0, y0, x1, y1)] in pixels of the 416x416 input
    """
    threshold = dec["threshold"]
    found = []
    for at in range(0, len(words), 4):
        where, logits, xy, wh = words[at : at + 4]
        stride, w, _ = dec["heads"][where >> 28]
        k, i = (where >> 16) & 0xFFF, where & 0xFFFF
        o, c = struct.unpack("<2e", struct.pack("<I", logits))
        if sigmoid(o) < threshold:
            continue
        score = sigmoid(o) * sigmoid(c)
        if score < threshold:
            continue
        b = struct.unpack("<4e", struct.pack("<2I", xy, wh))
        x = (b[0] + i % w) * stride
        y = (b[1] + i // w) * stride
        bw = math.exp(min(b[2], 10)) * stride
        bh = math.exp(min(b[3], 10)) * stride
        found.append((score, k, x - bw / 2, y - bh / 2, x + bw / 2, y + bh / 2))
    return nms(found, iou)


def nms(found, iou=0.45):
    """@brief Non-maximum suppression: drop boxes that overlap a better box of the same class."""
    found = sorted(found, reverse=True)
    kept = []
    for a in found:
        for b in kept:
            if a[1] == b[1]:
                iw = min(a[4], b[4]) - max(a[2], b[2])
                ih = min(a[5], b[5]) - max(a[3], b[3])
                union = (a[4] - a[2]) * (a[5] - a[3]) + (b[4] - b[2]) * (b[5] - b[3]) - iw * ih
                if iw > 0 and ih > 0 and iw * ih / union > iou:
                    break
        else:
            kept.append(a)
    return kept


def heads(meta, get, many=None):
    """@brief The detection heads of a planned network, for boxes().

    @param meta the .meta of host/yolox.py
    @param get  get(address, bytes) -> data
    @param many optional: many(list of addresses) -> 16-byte rows (faster)
    """
    found = meta["heads"]
    out = []
    for a, b in zip(found[0::2], found[1::2]):
        if a[2] == 80:
            classes, boxconv = meta["T"][a[1]], meta["T"][b[1]]
        else:
            classes, boxconv = meta["T"][b[1]], meta["T"][a[1]]
        n = boxconv["w"] * boxconv["h"]
        values = struct.unpack("<%de" % (8 * n), get(boxconv["addr"], 16 * n))

        def box(i, d=values):
            """box values (x y w h ...) of cell i"""
            return d[8 * i : 8 * i + 5]

        def obj(i, d=values):
            """object logit of cell i"""
            return d[8 * i + 4]

        if many:
            cache = {}

            def prefetch(cells, t=classes, n=n, cache=cache):
                """read the class logits of all these cells in one request"""
                if cells:
                    rows = many([t["addr"] + (p * n + i) * 16 for i in cells for p in range(10)])
                    for k, i in enumerate(cells):
                        cache[i] = sum(
                            (struct.unpack("<8e", r) for r in rows[10 * k : 10 * k + 10]), ()
                        )

            def cls(i, cache=cache, fetch=prefetch):
                """the 80 class logits of cell i (prefetched or read now)"""
                if i not in cache:
                    fetch([i])
                return cache[i]

        else:

            def cls(i, t=classes, n=n):
                """the 80 class logits of cell i, 10 reads"""
                return sum(
                    (
                        struct.unpack("<8e", get(t["addr"] + (p * n + i) * 16, 16))
                        for p in range(10)
                    ),
                    (),
                )

        out.append((416 // boxconv["w"], boxconv["w"], boxconv["h"], obj, box, cls))
        if many:
            out[-1] += (prefetch,)
    return out
