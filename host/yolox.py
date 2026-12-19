# SPDX-License-Identifier: MIT
"""@package yolox
@brief Plans YOLOX for the SHAVEs: tiles, DMA orders, jobs and the LEON program.

Usage: yolox.py MODEL.onnx OUT [-v] [-cam]

-cam adds a first layer that makes the picture from a raw camera frame
(IMX219, 1640 x 1232 Bayer, 16 bits per pixel, 2 lines of embedded data
first) at RAW: scaled to 416 x 312, the rest of the picture stays as it is
(grey). Its colour table (black level, white balance, gamma; 3 x 1024
bytes) is at meta["lut"] and can be rewritten for every frame.

Writes OUT.blob (weights, DMA orders, jobs, program; loaded to DDR at BLOB)
and OUT.meta (pickle, protocol 3: addresses, layer list, tensor places).

Memory plan:
- DDR: picture (416x416x3 bytes, BGR) at IMG, layer outputs from TENSORS,
  camera frame at RAW (with -cam), the blob at BLOB.
- CMX slice 13: the order table at TABLE, and two halves (HALVES, HALF_SIZE)
  that take turns holding the DMA orders and jobs of one layer.
- Each SHAVE's slice: data area DATA..DATA+DATA_SIZE, split in two for
  double buffering.

Tensors are stored as planes of 8 channels, [plane][y][x][8] in 16-bit
floats. Joined (concatenated) tensors share memory: the parts are written
straight into the joined tensor.

For each layer the planner tries many tilings (rows x columns x output
channel groups), estimates their time with a simple cost model and keeps
the fastest that fits. Layers whose DMA orders would not fit a half are
split by output channels.

Environment: SHAVES=1,2,... picks the SHAVEs (default 1-11: SHAVE 0 is
not reliable yet while DMA and computing overlap).
"""

import math
import os
import pickle
import struct
import sys

import numpy as np
import onnx
from onnx import numpy_helper, shape_inference

IMG, TENSORS, BLOB = 0x80000000, 0x80100000, 0x84000000
## Camera frame (-cam): address, size in pixels, lines of embedded data before the picture.
RAW, RAW_W, RAW_H, RAW_SKIP = 0x83000000, 1640, 1232, 2
## Camera picture: Bayer cells per output pixel (CELLS_NUM / CELLS_DEN) and output lines.
CELLS_NUM, CELLS_DEN = RAW_W // 2, 416
CAM_H = RAW_H * CELLS_DEN // RAW_W
TABLE, HALVES, HALF_SIZE = 0x701A0000, (0x701A2000, 0x701B1000), 0xF000
## SHAVEs used, and how many.
SHAVES = [int(x) for x in os.environ.get("SHAVES", "1,2,3,4,5,6,7,8,9,10,11").split(",")]
NSHAVES = len(SHAVES)
## Data area in each SHAVE's slice.
DATA, DATA_SIZE = 0x8000, 0x16000
## Cost model: SHAVE clock, DMA bytes per second, cost of one DMA order and of one line
## (fitted to kit/t_prof.py measurements).
CLOCK, BANDWIDTH, ORDER_COST, LINE_COST = 600e6, 2.6e9, 1.1e-6, 0.08e-6
## Convolution cycles (shave/src/macloop.h): per pair of planes, odd plane, call per kernel
## position, rest of a cell of 4 places (SiLU, stores, loop).
PAIR_CYCLES, ONE_CYCLES, CALL_CYCLES, CELL4_CYCLES = 100, 115, 80, 200
## Words of one job, in the order of struct job in shave/src/yolo.c.
JOB_FIELDS = (
    "op",
    "in",
    "weights",
    "out",
    "tile_w",
    "tile_h",
    "in_planes",
    "out_groups",
    "out_w",
    "out_h",
    "ksize",
    "stride",
    "pad",
    "act",
    "in2",
    "done",
)


def align(x, a=16):
    """@brief Round @p x up to a multiple of @p a."""
    return (x + a - 1) // a * a


# ---- read the model

model = shape_inference.infer_shapes(onnx.load(sys.argv[1]))
graph = model.graph
weights = {i.name: numpy_helper.to_array(i) for i in graph.initializer}
shapes = {
    v.name: [d.dim_value for d in v.type.tensor_type.shape.dim]
    for v in list(graph.value_info) + list(graph.input) + list(graph.output)
}
nodes = [n for n in graph.node if n.op_type != "Constant"]
users = {}
for node in nodes:
    for i in node.input:
        users.setdefault(i, []).append(node)


def attr(node, key, default=None):
    """@brief Value of a node attribute."""
    return next(
        (onnx.helper.get_attribute_value(a) for a in node.attribute if a.name == key), default
    )


def find_layers():
    """@brief Turn the ONNX graph into layers (dicts with op, ins, out, ...).

    - The Slice nodes and the first Concat of the input are the "focus" step.
    - Conv followed by Sigmoid and Mul becomes one conv with act=1 (SiLU).
    - The 5x5 max pool and the 9x9 and 13x13 ones after it become one pool
      layer with the larger ones as "extra" outputs.
    - Concats of the detection heads (4 box + ... channels) and what
      follows them are left to the host (they only rearrange outputs).
    """
    layers = []
    skip = set()
    heads_done = False
    for node in nodes:
        out = node.output[0]
        if node.name in skip or out in skip:
            continue
        if node.op_type == "Slice":
            continue
        if (
            node.op_type == "Concat"
            and node.input[0] not in [l["out"] for l in layers]
            and not layers
        ):
            layers.append(dict(op="focus", ins=[], out=out))
            continue
        if node.op_type == "Conv":
            w = weights[node.input[1]]
            b = weights[node.input[2]]
            after = users[out]
            act = 0
            name = out
            if len(after) == 2 and {x.op_type for x in after} == {"Sigmoid", "Mul"}:
                act = 1
                name = [x for x in after if x.op_type == "Mul"][0].output[0]
                skip |= {x.output[0] for x in after}
            assert attr(node, "group", 1) == 1
            layers.append(
                dict(
                    op="conv",
                    ins=[node.input[0]],
                    out=name,
                    w=w,
                    b=b,
                    k=w.shape[2],
                    s=attr(node, "strides")[0],
                    p=attr(node, "pads")[0],
                    act=act,
                )
            )
        elif node.op_type == "Add":
            layers.append(dict(op="add", ins=list(node.input), out=out))
        elif node.op_type == "Resize":
            layers.append(dict(op="up", ins=[node.input[0]], out=out))
        elif node.op_type == "MaxPool":
            k = attr(node, "kernel_shape")[0]
            if k == 5:
                layers.append(dict(op="pool", ins=[node.input[0]], out=out, extra=[]))
            else:
                layers[-1]["extra"].append(out)
                assert k == (9, 13)[len(layers[-1]["extra"]) - 1]
        elif node.op_type == "Concat" and not heads_done:
            if shapes[node.input[0]][1] == 4:
                smallest = min(
                    shapes[x.input[0]][2]
                    for x in nodes
                    if x.op_type == "Concat" and shapes[x.input[0]][1] == 4
                )
                heads_done = True if shapes[node.input[0]][2] == smallest else False
            else:
                layers.append(dict(op="cat", ins=list(node.input), out=out))
    # the box (4) and object (1) outputs read the same input: one layer
    merged = []
    for l in layers:
        prev = merged[-1] if merged else None
        if (
            l["op"] == "conv"
            and l["w"].shape[0] == 1
            and prev["op"] == "conv"
            and prev["ins"] == l["ins"]
            and prev["w"].shape[0] == 4
        ):
            prev["w"] = np.concatenate([prev["w"], l["w"]])
            prev["b"] = np.concatenate([prev["b"], l["b"]])
        else:
            merged.append(l)
    return merged


layers = find_layers()

# ---- places in DDR; the parts of a joined tensor live inside it

## tensor name -> dict(addr, c (planes), h, w)
tensors = {}
next_free = TENSORS
## part of a joined tensor -> (joined tensor, first plane)
part_of = {}
for l in layers:
    if l["op"] == "cat":
        c = 0
        for i in l["ins"]:
            assert i not in part_of and shapes[i][1] % 8 == 0
            part_of[i] = (l["out"], c // 8)
            c += shapes[i][1]


def place(name):
    """@brief DDR place of a tensor, allocated on first use."""
    global next_free
    if name in tensors:
        return tensors[name]
    _, c, h, w = shapes[name]
    c = align(c, 8) // 8
    if name in part_of:
        joined, plane = part_of[name]
        t = dict(place(joined))
        t["addr"] += plane * t["h"] * t["w"] * 16
        t["c"] = c
    else:
        t = dict(addr=next_free, c=c, h=h, w=w)
        next_free = align(next_free + c * h * w * 16, 64)
    tensors[name] = t
    return t


for l in layers:
    for t in l["ins"] + [l["out"]] + l.get("extra", []):
        place(t)
assert next_free <= IMG + (RAW - IMG if "-cam" in sys.argv else BLOB - IMG)

blob = bytearray()


def put(data, a=16):
    """@brief Append @p data to the blob, aligned to @p a; returns its DDR address."""
    blob.extend(bytes(-len(blob) % a))
    addr = BLOB + len(blob)
    blob.extend(data)
    return addr


def cut(n, k):
    """@brief Split range(n) into k nearly equal parts: [(start, end)]."""
    return [(i * n // k, (i + 1) * n // k) for i in range(k)]


def order(src, dst, line, lines, src_stride, dst_stride, planes=1, src_plane=0, dst_plane=0, ch=1):
    """@brief One internal DMA order (12 words, see struct cdma_order in host/sim.c).

    Copies @p planes planes of @p lines lines of @p line bytes each.
    The "next" word is filled in when orders are chained.
    """
    return [
        0,
        0xF80000F5 | (ch + 13) << 12,
        src,
        dst,
        line * lines,
        planes - 1,
        line,
        src_stride,
        line,
        dst_stride,
        src_plane,
        dst_plane,
    ]


# ---- jobs
# Every job is a dict:
#   tile, g:   position (for sorting)
#   ins:       [(key, fn(dst) -> order, bytes to move, room needed)]; the key
#              tells whether the buffer already holds the data
#   out:       fn(src) -> order (or list of orders) that stores the result
#   osize:     output bytes
#   cyc:       estimated SHAVE cycles
#   w:         the job's fields (struct job)


def conv_jobs(l, nh, nw, ng, major):
    """@brief Jobs of a convolution, split into nh rows x nw columns x ng channel groups.

    @param l     the layer
    @param nh    rows of tiles
    @param nw    columns of tiles
    @param ng    output channel groups
    @param major "g": sort by channel group (weights stay), "t": by tile (inputs stay)
    """
    src_t, dst_t = tensors[l["ins"][0]], tensors[l["out"]]
    k, s, p = l["k"], l["s"], l["p"]
    jobs = []
    for y0, y1 in cut(dst_t["h"], nh):
        for x0, x1 in cut(dst_t["w"], nw):
            groups = [(a + l["g"][0], b + l["g"][0]) for a, b in cut(l["g"][1] - l["g"][0], ng)]
            for g0, g1 in groups:
                # input window of this tile, and which borders lie outside the picture
                iy0, iy1, ix0, ix1 = (
                    y0 * s - p,
                    (y1 - 1) * s - p + k,
                    x0 * s - p,
                    (x1 - 1) * s - p + k,
                )
                th, tw = iy1 - iy0, ix1 - ix0
                top, bottom = max(0, -iy0), max(0, iy1 - src_t["h"])
                left, right = max(0, -ix0), max(0, ix1 - src_t["w"])
                assert max(top, bottom, left, right) <= 1
                ww = tw - left - right
                hh = th - top - bottom
                src = src_t["addr"] + ((iy0 + top) * src_t["w"] + ix0 + left) * 16
                skip = (top * tw + left) * 16
                group_bytes = 16 * (1 + k * k * src_t["c"] * 8)

                def fetch_in(d, a=(src, skip, ww, hh, tw, th)):
                    return order(
                        a[0],
                        d + a[1],
                        a[2] * 16,
                        a[3],
                        src_t["w"] * 16,
                        a[4] * 16,
                        src_t["c"],
                        src_t["w"] * src_t["h"] * 16,
                        a[4] * a[5] * 16,
                    )

                def fetch_w(d, a=(g0, g1, group_bytes)):
                    return order(
                        l["wa"] + a[0] * a[2],
                        d,
                        (a[1] - a[0]) * a[2],
                        1,
                        (a[1] - a[0]) * a[2],
                        (a[1] - a[0]) * a[2],
                    )

                oh, ow = y1 - y0, x1 - x0

                def store(d, a=(y0, x0, g0, g1, oh, ow)):
                    return order(
                        d,
                        dst_t["addr"]
                        + (a[2] * dst_t["h"] * dst_t["w"] + a[0] * dst_t["w"] + a[1]) * 16,
                        a[5] * 16,
                        a[4],
                        a[5] * 16,
                        dst_t["w"] * 16,
                        a[3] - a[2],
                        a[4] * a[5] * 16,
                        dst_t["w"] * dst_t["h"] * 16,
                        ch=2,
                    )

                c = src_t["c"]
                # 4 places: per kernel position the assembly loop (100 cycles per pair of
                # planes, MAC_ONE for an odd plane) and its call; 1 place: the C kernel
                cell4 = (
                    k * k * (c // 2 * PAIR_CYCLES + c % 2 * ONE_CYCLES + CALL_CYCLES) + CELL4_CYCLES
                )
                cell1 = k * k * (c * 54 + 12) + 90
                if not (k == 1 and s == 1):
                    cells = (ow // 4 * cell4 + ow % 4 * cell1) * oh
                else:
                    cells = (ow * oh // 4) * cell4 + (ow * oh % 4) * cell1
                jobs.append(
                    dict(
                        tile=(y0, x0),
                        g=g0,
                        ins=[
                            (("i", y0, x0), fetch_in, ww * hh * c * 16, tw * th * c * 16),
                            (("w", g0), fetch_w, (g1 - g0) * group_bytes, (g1 - g0) * group_bytes),
                        ],
                        out=store,
                        osize=oh * ow * (g1 - g0) * 16,
                        cyc=(g1 - g0) * cells,
                        w=dict(
                            op=0,
                            tile_w=tw,
                            tile_h=th,
                            in_planes=c,
                            out_groups=g1 - g0,
                            out_w=ow,
                            out_h=oh,
                            ksize=k,
                            stride=s,
                            pad=left | right << 1 | top << 2 | bottom << 3,
                            act=l["act"],
                        ),
                    )
                )
    if major == "g":
        jobs.sort(key=lambda j: j["g"])
    return jobs


def plane_jobs(l, n, nh=1):
    """@brief Jobs of add, upsample or pool: n plane groups x nh row bands."""
    src_t = tensors[l["ins"][0]]
    dst_t = tensors[l["out"]]
    jobs = []
    op = l["op"]
    w, h = src_t["w"], src_t["h"]
    plane = w * h * 16
    for g0, g1 in cut(src_t["c"], n):
        for y0, y1 in cut(h, nh):
            c = g1 - g0
            t = y1 - y0

            def fetch(d, X, a=(g0, c, y0, t)):
                return order(
                    X["addr"] + a[0] * plane + a[2] * w * 16,
                    d,
                    w * 16,
                    a[3],
                    w * 16,
                    w * 16,
                    a[1],
                    plane,
                    w * a[3] * 16,
                )

            ins = [(("a", g0, y0), lambda d, f=fetch: f(d, src_t), c * w * t * 16, c * w * t * 16)]
            if op == "add":
                second = tensors[l["ins"][1]]
                ins.append(
                    (("b", g0, y0), lambda d, f=fetch: f(d, second), c * w * t * 16, c * w * t * 16)
                )
            if op == "pool":
                ins.append((("t",), None, 0, plane))  # scratch plane
            factor = 2 if op == "up" else 1
            outputs = 3 if op == "pool" else 1
            ow, oh = w * factor, t * factor
            if op == "pool":
                assert nh == 1 and [tensors[e]["addr"] for e in l["extra"]] == [
                    dst_t["addr"] + src_t["c"] * plane,
                    dst_t["addr"] + 2 * src_t["c"] * plane,
                ]

            def store(d, a=(g0, c, y0, ow, oh, factor)):
                return [
                    order(
                        d + q * a[1] * plane,
                        dst_t["addr"]
                        + (q * src_t["c"] + a[0]) * dst_t["w"] * dst_t["h"] * 16
                        + a[2] * a[5] * dst_t["w"] * 16,
                        a[3] * 16,
                        a[4],
                        a[3] * 16,
                        dst_t["w"] * 16,
                        a[1],
                        a[3] * a[4] * 16,
                        dst_t["w"] * dst_t["h"] * 16,
                        ch=2,
                    )
                    for q in range(outputs)
                ]

            jobs.append(
                dict(
                    tile=(y0,),
                    g=g0,
                    ins=ins,
                    out=store,
                    osize=c * ow * oh * 16 * outputs,
                    cyc=c * w * t * {"add": 6, "up": 14, "pool": 200}[op],
                    w=dict(
                        op={"add": 1, "up": 2, "pool": 3}[op],
                        tile_w=w,
                        tile_h=t,
                        in_planes=c,
                        out_w=ow,
                        out_h=oh,
                    ),
                )
            )
    return jobs


def focus_jobs(l, nh):
    """@brief Jobs of the focus step, in nh row bands."""
    dst_t = tensors[l["out"]]
    jobs = []
    for y0, y1 in cut(dst_t["h"], nh):
        oh = y1 - y0
        line = dst_t["w"] * 6  # bytes of one picture line

        def fetch(d, a=(y0, oh)):
            return order(
                IMG + a[0] * 2 * line, d, line * 2 * a[1], 1, line * 2 * a[1], line * 2 * a[1]
            )

        def store(d, a=(y0, oh)):
            return order(
                d,
                dst_t["addr"] + a[0] * dst_t["w"] * 16,
                dst_t["w"] * 16,
                a[1],
                dst_t["w"] * 16,
                dst_t["w"] * 16,
                2,
                dst_t["w"] * a[1] * 16,
                dst_t["w"] * dst_t["h"] * 16,
                ch=2,
            )

        jobs.append(
            dict(
                tile=(y0,),
                g=0,
                ins=[(("i", y0), fetch, line * 2 * oh, align(line * 2 * oh))],
                out=store,
                osize=oh * dst_t["w"] * 32,
                cyc=oh * dst_t["w"] * 70,
                w=dict(op=4, tile_w=dst_t["w"] * 2, tile_h=oh * 2, out_w=dst_t["w"], out_h=oh),
            )
        )
    return jobs


def camera_jobs(l, nh, nw):
    """@brief Jobs of the camera layer (op 5 in yolo.c), in nh row bands x nw columns."""
    lut = l["lut"]
    jobs = []

    def cell(v):
        """first raw column (or row) of output pixel v"""
        return 2 * (v * CELLS_NUM // CELLS_DEN)

    for y0, y1 in cut(CAM_H, nh):
        for x0, x1 in cut(416, nw):
            ry0, ry1 = cell(y0), cell(y1 - 1) + 4
            rx0, rx1 = cell(x0) // 8 * 8, align(cell(x1 - 1) + 4, 8)
            tw, th = rx1 - rx0, ry1 - ry0

            def fetch(d, a=(rx0, ry0, tw, th)):
                """the raw tile into the SHAVE's buffer d"""
                return order(
                    RAW + ((a[1] + RAW_SKIP) * RAW_W + a[0]) * 2,
                    d,
                    a[2] * 2,
                    a[3],
                    RAW_W * 2,
                    a[2] * 2,
                )

            def store(d, a=(x0, y0, x1 - x0, y1 - y0)):
                """the BGR tile from d into the picture"""
                return order(
                    d, IMG + (a[1] * 416 + a[0]) * 3, a[2] * 3, a[3], a[2] * 3, 416 * 3, ch=2
                )

            jobs.append(
                dict(
                    tile=(y0, x0),
                    g=0,
                    ins=[
                        (("r", y0, x0), fetch, tw * th * 2, tw * th * 2),
                        (("lut",), lambda d: order(lut, d, 3072, 1, 3072, 3072), 3072, 3072),
                    ],
                    out=store,
                    osize=(x1 - x0) * (y1 - y0) * 3,
                    cyc=(x1 - x0) * (y1 - y0) * 60,
                    w=dict(
                        op=5,
                        tile_w=tw,
                        tile_h=th,
                        out_w=x1 - x0,
                        out_h=y1 - y0,
                        ksize=x0,
                        stride=y0,
                        pad=rx0,
                        in_planes=ry0,
                        act=CELLS_NUM,
                        in2=CELLS_DEN,
                    ),
                )
            )
    return jobs


def buffer_sizes(jobs):
    """@brief Room per input buffer and for the output, the largest over all jobs."""
    k = max(len(j["ins"]) for j in jobs)
    return [max(align(j["ins"][q][3]) for j in jobs) for q in range(k)] + [
        max(align(j["osize"]) for j in jobs)
    ]


def schedule(jobs, double):
    """@brief Hand out jobs to the SHAVEs in steps, place their buffers and estimate the time.

    Each SHAVE gets a run of neighbouring jobs; a buffer whose data is
    still there from the previous job is not fetched again.

    @param jobs   the jobs, in order
    @param double True: double buffering (fetch the next step while computing); an input
                  that stays the same during each SHAVE's run then has a single buffer
    @return dict(steps, dbl, t, tc, tio, nord, per_step) or None if the buffers do not fit;
            steps: [[(shave index, job, [(addr, fetch fn or None, bytes)], out addr)]];
            per_step: [(bytes fetched, fetch orders, bytes stored, store orders,
            most estimated cycles of a job, lines fetched, lines stored)]
    """
    sizes = buffer_sizes(jobs)
    n = len(jobs)
    runs = [jobs[i * n // NSHAVES : (i + 1) * n // NSHAVES] for i in range(NSHAVES)]
    nq = len(sizes) - 1
    # with double buffering, an input that stays the same for each SHAVE's whole run has a
    # single buffer (fetched before the first step); the others and the output get two
    fixed = [
        bool(double) and all(len({j["ins"][q][0] for j in run}) <= 1 for run in runs)
        for q in range(nq)
    ]
    fixed_size = sum(sizes[q] for q in range(nq) if fixed[q])
    half = sum(sizes[q] for q in range(nq) if not fixed[q]) + sizes[-1]
    if fixed_size + (2 if double else 1) * half > DATA_SIZE:
        return None
    steps = []
    holds = {}
    for s in range(max(map(len, runs))):
        step = []
        for i in range(NSHAVES):
            if s >= len(runs[i]):
                continue
            j = runs[i][s]
            buf = s % 2 if double else 0
            a, b = DATA, DATA + fixed_size + buf * half
            placed = []
            for q, (key, fn, nbytes, _) in enumerate(j["ins"]):
                slot = 0 if fixed[q] else buf
                new = holds.get((i, slot, q)) != key
                holds[i, slot, q] = key
                if fixed[q]:
                    placed.append((a, fn if new else None, nbytes if new else 0))
                    a += sizes[q]
                else:
                    placed.append((b, fn if new else None, nbytes if new else 0))
                    b += sizes[q]
            step.append((i, j, placed, b))
        steps.append(step)

    def flat(r):
        return r if isinstance(r[0], list) else [r]

    def lines(r):
        """lines moved by orders: bytes per plane / line bytes x planes"""
        return sum(o[4] // max(o[6], 1) * (o[5] + 1) for o in flat(r))

    for x in steps:
        for _, j, _, _ in x:
            if "lines" not in j:  # per job once: lines of each input, lines of the output
                j["lines"] = [lines(fn(0)) if fn else 0 for _, fn, _, _ in j["ins"]], lines(
                    j["out"](0)
                )

    t_in = [
        sum(p[2] for x in st for p in x[2]) / BANDWIDTH
        + ORDER_COST * sum(p[1] is not None for x in st for p in x[2])
        + LINE_COST * sum(x[1]["lines"][0][q] for x in st for q, p in enumerate(x[2]) if p[1])
        for st in steps
    ]
    t_out = [
        sum(x[1]["osize"] for x in st) / BANDWIDTH
        + ORDER_COST * len(st)
        + LINE_COST * sum(x[1]["lines"][1] for x in st)
        for st in steps
    ]
    t_calc = [max(x[1]["cyc"] for x in st) / CLOCK + 3e-6 for st in steps]
    k = len(steps)

    def t_next_in(s):
        return t_in[s + 1] if s + 1 < k else 0

    if double:
        t = (
            t_in[0]
            + t_out[-1]
            + sum(max(t_calc[s], t_next_in(s) + (t_out[s - 1] if s else 0)) for s in range(k))
        )
    else:
        t = t_in[0] + t_out[-1] + (sum(t_calc) + sum(t_in[1:]) + sum(t_out[:-1]))
    orders = sum(sum(p[1] is not None for x in st for p in x[2]) + 3 * len(st) for st in steps)
    per_step = [
        (
            sum(p[2] for x in st for p in x[2]),
            sum(p[1] is not None for x in st for p in x[2]),
            sum(x[1]["osize"] for x in st),
            len(st),
            max(x[1]["cyc"] for x in st),
            sum(x[1]["lines"][0][q] for x in st for q, p in enumerate(x[2]) if p[1]),
            sum(x[1]["lines"][1] for x in st),
        )
        for st in steps
    ]
    return dict(
        steps=steps,
        dbl=double,
        t=t,
        tc=sum(t_calc),
        tio=sum(t_in) + sum(t_out),
        nord=orders,
        per_step=per_step,
    )


def best_plan(l):
    """@brief The fastest schedule of a layer whose orders and jobs fit a half, or None."""
    if l["op"] == "camera":
        candidates = [camera_jobs(l, nh, nw) for nh in (24, 39, 52, 78, 104, 156) for nw in (1, 2)]
    elif l["op"] == "focus":
        candidates = [focus_jobs(l, n) for n in (24, 36, 48, 60)]
    elif l["op"] in ("add", "up", "pool"):
        src_t = tensors[l["ins"][0]]
        candidates = [
            plane_jobs(l, n, nh)
            for n in range(1, src_t["c"] + 1)
            for nh in ((1,) if l["op"] == "pool" else (1, 2, 3, 4, 6, 12, 24))
            if nh <= src_t["h"]
        ]
    else:
        dst_t = tensors[l["out"]]
        src_t = tensors[l["ins"][0]]
        tilings = []
        groups = l["g"][1] - l["g"][0]
        group_bytes = 16 * (1 + l["k"] ** 2 * src_t["c"] * 8)
        for nh in sorted({math.ceil(dst_t["h"] / q) for q in range(1, dst_t["h"] + 1)}):
            for nw in (1, 2, 3, 4):
                if nw > dst_t["w"] // 4:
                    continue
                for ng in sorted({math.ceil(dst_t["c"] / q) for q in range(1, groups + 1)}):
                    njobs = nh * nw * ng
                    hh, ww, cc = (
                        math.ceil(dst_t["h"] / nh),
                        math.ceil(dst_t["w"] / nw),
                        math.ceil(groups / ng),
                    )
                    mem = (
                        (hh * l["s"] + 2) * (ww * l["s"] + 2) * src_t["c"] * 16
                        + cc * group_bytes
                        + hh * ww * cc * 16
                    )
                    if mem < DATA_SIZE * 1.1 and njobs <= 1200 and (njobs >= 12 or njobs == groups):
                        tilings += [(nh, nw, ng)]

        def rough(tiling):
            """rough estimate first, exact plans only for the most promising tilings"""
            nh, nw, ng = tiling
            rounds = math.ceil(nh * nw * ng / 12)
            return (
                rounds
                * math.ceil(dst_t["h"] / nh)
                * math.ceil(dst_t["w"] / nw / 4)
                * math.ceil(groups / ng)
            )

        tilings.sort(key=rough)
        candidates = [conv_jobs(l, *tiling, major) for tiling in tilings[:40] for major in "gt"]
    plans = [
        x
        for jobs in candidates
        for double in (0, 1)
        for x in [schedule(jobs, double)]
        if x and x["nord"] * 48 + len(x["steps"]) * 12 * 64 < HALF_SIZE
    ]
    return min(plans, key=lambda x: x["t"], default=None)


# ---- weights into the blob

prog = []
table = []
info = []
real = [l for l in layers if l["op"] != "cat"]
for l in real:
    if l["op"] == "conv":
        w, b = l["w"], l["b"]
        co, ci, k, _ = w.shape
        C, D = align(co, 8), align(ci, 8)
        x = np.zeros((C, D, k, k), np.float32)
        x[:co, :ci] = w
        bias = np.zeros(C, np.float32)
        bias[:co] = b
        assert np.abs(x).max() < 65000 and np.abs(bias).max() < 65000
        # per group of 8 outputs: bias, then [ky][kx][input plane][8 inputs][8 outputs]
        x = x.reshape(C // 8, 8, D // 8, 8, k, k).transpose(0, 4, 5, 2, 3, 1).reshape(C // 8, -1)
        h = np.concatenate([bias.reshape(-1, 8), x], 1).astype(np.float16)
        h[np.abs(h) < 2**-14] = 0  # the SHAVE reads subnormals as zero
        l["wa"] = put(h.tobytes(), 64)


def default_lut():
    """@brief Colour table for the camera layer: black level 64, gamma 1/2.2, no white balance."""
    v = np.clip((np.arange(1024) - 64) / (1023 - 64), 0, 1) ** (1 / 2.2) * 255
    return np.tile(np.round(v).astype(np.uint8), 3).tobytes()


if "-cam" in sys.argv:
    real.insert(0, dict(op="camera", ins=[], out="camera", lut=put(default_lut(), 64)))

# ---- plans; layers whose order list would not fit are split by output channels

total_time = 0
plans = []
todo = list(real)
for l in todo:
    if l["op"] == "conv":
        l["g"] = (0, tensors[l["out"]]["c"])
while todo:
    l = todo.pop(0)
    plan = best_plan(l)
    if plan:
        plans.append((l, plan))
    else:
        a, b = l["g"]
        assert b - a > 1
        half = (a + b) // 2
        todo = [dict(l, g=(a, half)), dict(l, g=(half, b))] + todo
real = [l for l, _ in plans]

# ---- per layer: orders and jobs into a half, program entries
# Program entries (see run_program() in leon/monitor.c):
#   (0, channel, first order, count)  start DMA chain
#   (1, mask, 0, 0)                   wait for DMA channels (bit 13+channel)
#   (2, SHAVE mask, 0x10, job list)   start SHAVEs
#   (3, SHAVE mask, 0, job list)      wait for SHAVEs

WAIT_IN, WAIT_OUT = (1, 0x4000, 0, 0), (1, 0x8000, 0, 0)  # channel 1 fetches, channel 2 stores
for n, (l, plan) in enumerate(plans):
    base = HALVES[n % 2]
    steps = plan["steps"]
    orders = []
    jobs = []
    chains = {}

    def chain(new):
        """append orders, linked to each other; returns (first address, count)"""
        if not new:
            return None
        first = len(orders)
        orders.extend(new)
        for q in range(first, len(orders) - 1):
            orders[q][0] = base + 48 * (q + 1)
        return (base + 48 * first, len(new))

    for s, step in enumerate(steps):
        row = [0] * (16 * 12)
        mask = 0
        fetches = []
        stores = []
        for i, j, placed, out_addr in step:
            i = SHAVES[i]
            slice_addr = 0x70000000 + 0x20000 * i
            for a, fn, _ in placed:
                if fn:
                    fetches.append(fn(slice_addr + a))
            r = j["out"](slice_addr + out_addr)
            stores += r if isinstance(r[0], list) else [r]
            fields = dict(j["w"], **{"in": slice_addr + placed[0][0], "out": slice_addr + out_addr})
            if len(placed) > 1:
                fields["in2" if l["op"] in ("add", "pool") else "weights"] = (
                    slice_addr + placed[1][0]
                )
            row[16 * i : 16 * i + 16] = [fields.get(f, 0) for f in JOB_FIELDS]
            mask |= 1 << i
        chains[s] = (chain(fetches), chain(stores), mask)
        jobs += row
    jobs_addr = align(base + 48 * len(orders))
    data = struct.pack("<%dI" % (12 * len(orders)), *[v for o in orders for v in o])
    data += bytes(jobs_addr - base - len(data)) + struct.pack("<%dI" % len(jobs), *jobs)
    assert len(data) <= HALF_SIZE, len(data)
    table.append(order(put(data), base, len(data), 1, len(data), len(data), ch=2))
    first = len(prog)
    # this layer's orders and jobs into CMX (channel 0 is left alone, as Google does)
    prog += [(0, 2, TABLE + 48 * n, 1), (1, 0x8000, 0, 0)]
    k = len(steps)

    def fetch_entries(s):
        return [(0, 1, *chains[s][0])] if s < k and chains[s][0] else []

    def store_entries(s):
        return [(0, 2, *chains[s][1])]

    def start_entry(s):
        return (2, chains[s][2], 0x10, jobs_addr + 64 * 12 * s)

    def wait_entry(s):
        return (3, chains[s][2], 0, jobs_addr + 64 * 12 * s)

    prog += fetch_entries(0) + [WAIT_IN]
    for s in range(k):
        prog.append(start_entry(s))
        if plan["dbl"]:
            a = fetch_entries(s + 1)
            b = store_entries(s - 1) if s else []
            prog += a + b + ([WAIT_IN] if a else []) + ([WAIT_OUT] if b else []) + [wait_entry(s)]
        else:
            prog.append(wait_entry(s))
            a = fetch_entries(s + 1)
            prog += store_entries(s) + a + ([WAIT_IN] if a else []) + [WAIT_OUT]
    if plan["dbl"]:
        prog += store_entries(k - 1) + [WAIT_OUT]
    total_time += plan["t"]
    last_part = "g" not in l or l["g"][1] == tensors[l["out"]]["c"]
    info.append(
        dict(
            name=l["out"],
            op=l["op"],
            first=first,
            count=len(prog) - first,
            est=plan["t"],
            dbl=plan["dbl"],
            per_step=plan["per_step"],
            outs=[l["out"]] + l.get("extra", []) if last_part and l["op"] != "camera" else [],
        )
    )
    if "-v" in sys.argv:
        print(
            n,
            l["op"],
            l["out"],
            shapes[l["out"]][1:] if l["out"] in shapes else [3, CAM_H, 416],
            "steps %d dbl %d calc %.2f io %.2f total %.2f ms"
            % (len(steps), plan["dbl"], plan["tc"] * 1e3, plan["tio"] * 1e3, plan["t"] * 1e3),
        )

# ---- write it all

heads = [
    (l["ins"][0], l["out"], shapes[l["out"]][1])
    for l in real
    if l["op"] == "conv" and not l["act"] and l["g"][0] == 0
]


def half_key(x):
    """@brief Order key of the 16-bit float @p x, as half_key() in leon/monitor.c."""
    h = int(np.float16(x).view(np.uint16))
    h = 0 if h == 0x8000 else h
    return 0x7FFF - (h & 0x7FFF) if h & 0x8000 else h | 0x8000


# ---- last program entry: candidate boxes from the heads, on the LEON (decode_heads() in
# leon/monitor.c), so the host reads only a few rows. Pairs of heads as kit/yolo_post.py heads().
DEC_THRESHOLD, DEC_ROWS = 0.3, 1024
dec_heads = []
for a, b in zip(heads[0::2], heads[1::2]):
    classes, boxes_t = (
        (tensors[a[1]], tensors[b[1]]) if a[2] == 80 else (tensors[b[1]], tensors[a[1]])
    )
    dec_heads.append((boxes_t["addr"], classes["addr"], boxes_t["w"], boxes_t["h"]))
# a little below logit(threshold) in 16-bit floats: the rows are a superset of the boxes
limit = np.nextafter(np.float16(math.log(DEC_THRESHOLD / (1 - DEC_THRESHOLD))), np.float16(-10))
dec_out = put(bytes(4 + 16 * DEC_ROWS), 64)
dec_params = put(
    struct.pack(
        "<%dI" % (4 + 3 * len(dec_heads)),
        half_key(limit),
        len(dec_heads),
        dec_out,
        DEC_ROWS,
        *[v for a, c, w, h in dec_heads for v in (a, c, w * h)],
    )
)
prog.append((4, dec_params, 0, 0))

assert pickle.load(open("build/yolo.prog", "rb"))[0][0] & 0x1FFFF == 0x10, "SHAVE entry moved"
prog_addr = put(struct.pack("<%dI" % (4 * len(prog)), *[v for p in prog for v in p]), 64)
blob.extend(bytes(-len(blob) % 4))
open(sys.argv[2] + ".blob", "wb").write(blob)
meta = dict(
    blob=BLOB,
    size=len(blob),
    prog=prog_addr,
    n=len(prog),
    table=struct.pack("<%dI" % (12 * len(table)), *[v for t in table for v in t]),
    tab=TABLE,
    img=IMG,
    raw=RAW if "-cam" in sys.argv else None,
    lut=real[0]["lut"] if "-cam" in sys.argv else None,
    info=info,
    T=tensors,
    sh={k: v for k, v in shapes.items() if k in tensors},
    heads=heads,
    dec=dict(
        out=dec_out,
        rows=DEC_ROWS,
        threshold=DEC_THRESHOLD,
        heads=[(416 // w, w, h) for _, _, w, h in dec_heads],
    ),
    end=next_free,
)
pickle.dump(meta, open(sys.argv[2] + ".meta", "wb"), protocol=3)
print(
    "%d layers, blob %.1f MB, layers in DDR %.1f MB, %d program entries, estimate %.0f ms"
    % (len(real), len(blob) / 1e6, (next_free - TENSORS) / 1e6, len(prog), total_time * 1e3)
)
