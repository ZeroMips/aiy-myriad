// SPDX-License-Identifier: MIT
/**
 * @file sim.c
 * @brief Runs a planned network on the host, exactly as the chip would.
 *
 * Executes the LEON program written by host/yolox.py: internal DMA orders
 * are carried out as copies, SHAVE jobs run the real SHAVE source
 * (shave/src/yolo.c built with -DHOST). On the way it checks that
 * - every DMA order has the shape the planner promises,
 * - DMA only writes into the data areas of CMX,
 * - no DMA touches memory a busy SHAVE is still using.
 *
 * Usage: sim BLOB blob_addr TABLE table_addr IMAGE prog_addr entries OUT
 * (host/sim.sh fills in the numbers). OUT receives the whole simulated DDR.
 *
 * Build:
 * gcc -O3 -DHOST -mavx2 -mf16c -fexcess-precision=16 -ffp-contract=off \
 *     -fno-strict-aliasing host/sim.c -o build/sim
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../shave/src/yolo.c"

#define CMX_BASE	0x70000000u
#define CMX_SIZE	(2u << 20)
#define DDR_BASE	0x80000000u
#define DDR_SIZE	(80u << 20)	/* only the part the network uses */
#define NUM_SHAVES	12

unsigned char *cmx, *ddr;

/** One internal DMA order, 48 bytes, as the controller reads it. */
struct cdma_order {
	u32 next;		/**< next order in the chain, 0 = last */
	u32 cfg;		/**< bits 12-15: channel + 13 */
	u32 src;
	u32 dst;
	u32 len;		/**< bytes per plane */
	u32 planes;		/**< number of planes - 1 */
	u32 src_width;		/**< bytes per source line */
	u32 src_stride;
	u32 dst_width;		/**< bytes per destination line */
	u32 dst_stride;
	u32 src_plane_stride;
	u32 dst_plane_stride;
};

/**
 * @brief Host pointer for a chip address range; exits if it is not
 *        inside simulated DDR or CMX.
 */
static u8 *chip_ptr(u32 addr, u32 len)
{
	if (addr >= DDR_BASE && addr + len <= DDR_BASE + DDR_SIZE)
		return ddr + (addr - DDR_BASE);
	if (addr >= CMX_BASE && addr + len <= CMX_BASE + CMX_SIZE)
		return cmx + (addr - CMX_BASE);
	printf("bad address %08x\n", addr);
	exit(1);
}

/** @brief Read a whole file to @p p. */
static void read_file(const char *name, u8 *p)
{
	FILE *f = fopen(name, "rb");
	long n;

	if (!f) {
		perror(name);
		exit(1);
	}
	fseek(f, 0, SEEK_END);
	n = ftell(f);
	rewind(f);
	if (fread(p, 1, n, f) != n)
		exit(1);
	fclose(f);
}

/** Copies of the jobs the SHAVEs are working on, and a mask of busy SHAVEs. */
static struct job busy[NUM_SHAVES];
static u32 busy_mask;

/**
 * @brief Memory a job uses.
 *
 * @param j    the job
 * @param part 0 input, 1 weights or second input, 2 output
 * @param addr out: start address
 * @return length in bytes, 0 if the job has no such part
 */
static u32 job_range(struct job *j, int part, u32 *addr)
{
	if (part == 0) {
		*addr = j->in;
		return j->op == OP_FOCUS ? j->tile_w * 3 * j->tile_h :
		       j->op == OP_CAMERA ? j->tile_w * 2 * j->tile_h :
					   j->tile_w * j->tile_h * j->in_planes * 16;
	}
	if (part == 1) {
		*addr = j->op == OP_CONV || j->op == OP_CAMERA ? j->weights : j->in2;
		return j->op == OP_CAMERA ? 3 * 1024 :
		       j->op == OP_CONV ?
			       j->out_groups * (1 + j->ksize * j->ksize * j->in_planes * 8) * 16 :
		       j->op == OP_ADD ? j->tile_w * j->tile_h * j->in_planes * 16 :
		       j->op == OP_POOL ? j->tile_w * j->tile_h * 16 :
					  0;
	}
	*addr = j->out;
	return j->op == OP_CONV ? j->out_w * j->out_h * j->out_groups * 16 :
	       j->op == OP_UPSAMPLE ? j->out_w * j->out_h * j->in_planes * 16 :
	       j->op == OP_POOL ? 3 * j->tile_w * j->tile_h * j->in_planes * 16 :
	       j->op == OP_FOCUS ? j->out_w * j->out_h * 32 :
	       j->op == OP_CAMERA ? j->out_w * j->out_h * 3 :
				   j->tile_w * j->tile_h * j->in_planes * 16;
}

/**
 * @brief Check a DMA access against the memory of all busy SHAVEs.
 *
 * Reading memory a SHAVE reads is fine; anything else is a clash.
 *
 * @param addr  start of the DMA access
 * @param len   length in bytes
 * @param write 1 for a DMA write, 0 for a read
 * @param entry program entry, for the message
 * @return 1 on a clash (after printing it), else 0
 */
static int clash(u32 addr, u32 len, int write, u32 entry)
{
	for (int s = 0; s < NUM_SHAVES; s++) {
		if (!(busy_mask >> s & 1))
			continue;
		for (int part = 0; part < 3; part++) {
			u32 a, l = job_range(&busy[s], part, &a);

			if (l && addr < a + l && a < addr + len && (write || part == 2)) {
				printf("entry %u: DMA %s %08x+%x while SHAVE %d uses %08x+%x (part %d)\n",
				       entry, write ? "writes" : "reads", addr, len, s, a, l, part);
				return 1;
			}
		}
	}
	return 0;
}

/** @brief 1 if a DMA write to @p dst of @p len bytes stays in the allowed CMX areas. */
static int cmx_target_ok(u32 dst, u32 len)
{
	u32 rel = dst - CMX_BASE;

	if (dst >> 28 != 7)
		return 1;	/* DDR */
	/* data area of a SHAVE slice */
	if ((rel >> 17) < NUM_SHAVES && (rel & 0x1ffff) >= 0x8000 &&
	    (rel & 0x1ffff) + len <= 0x1E000)
		return 1;
	/* the two halves for order lists and jobs in slice 13 */
	return dst >= 0x701A2000u && dst + len <= 0x701C0000u;
}

/**
 * @brief Carry out a chain of DMA orders on one channel (program entry kind 0).
 * @return the number of orders done, or -1 after an error
 */
static long run_dma(u32 entry, u32 channel, u32 addr, u32 count, long *bytes)
{
	for (u32 k = 0; k < count; k++) {
		struct cdma_order o;

		memcpy(&o, chip_ptr(addr, sizeof(o)), sizeof(o));
		if (((o.cfg >> 12) & 15) != channel + 13) {
			printf("wrong channel\n");
			return -1;
		}
		if (o.src_width != o.dst_width || o.len % o.src_width) {
			printf("order shape\n");
			return -1;
		}
		for (u32 p = 0; p <= o.planes; p++) {
			for (u32 y = 0; y < o.len / o.src_width; y++) {
				u32 d = o.dst + p * o.dst_plane_stride + y * o.dst_stride;

				if (!cmx_target_ok(d, o.dst_width)) {
					printf("entry %u: DMA writes %08x..+%x outside the data areas\n",
					       entry, d, o.dst_width);
					return -1;
				}
			}
		}
		for (u32 p = 0; p <= o.planes; p++)
			for (u32 y = 0; y < o.len / o.src_width; y++)
				if (clash(o.dst + p * o.dst_plane_stride + y * o.dst_stride,
					  o.dst_width, 1, entry) ||
				    clash(o.src + p * o.src_plane_stride + y * o.src_stride,
					  o.src_width, 0, entry))
					return -1;
		for (u32 p = 0; p <= o.planes; p++)
			for (u32 y = 0; y < o.len / o.src_width; y++)
				memcpy(chip_ptr(o.dst + p * o.dst_plane_stride + y * o.dst_stride,
						o.dst_width),
				       chip_ptr(o.src + p * o.src_plane_stride + y * o.src_stride,
						o.src_width),
				       o.src_width);
		*bytes += (long)o.len * (o.planes + 1);
		if (k + 1 < count) {
			addr = o.next;
		} else if (o.next) {
			printf("chain goes on\n");
			return -1;
		}
	}
	return count;
}

/** @brief Order key of a 16-bit float, as half_key() in leon/monitor.c. */
static u32 half_key(u32 h)
{
	if (h == 0x8000)
		h = 0;
	return h & 0x8000 ? 0x7fff - (h & 0x7fff) : h | 0x8000;
}

/**
 * @brief Program entry kind 4: candidate boxes from the detection heads,
 * as decode_heads() in leon/monitor.c (see there for the layouts).
 *
 * @return 0, or 1 if there were more rows than room
 */
static int decode_heads(u32 params)
{
	const u32 *p = (const u32 *)chip_ptr(params, 16);
	u32 threshold = p[0], heads = p[1], most = p[3], rows = 0;
	u32 *out = (u32 *)chip_ptr(p[2], 4 + 16 * most);
	int full = 0;

	for (u32 h = 0; h < heads; h++) {
		const u32 *head = (const u32 *)chip_ptr(params + 16 + 12 * h, 12);
		u32 cells = head[2];
		const u16 *box = (const u16 *)chip_ptr(head[0], 16 * cells);
		const u16 *cls = (const u16 *)chip_ptr(head[1], 160 * cells);

		for (u32 i = 0; i < cells; i++) {
			const u16 *cell = box + 8 * i;
			u32 best = 0, best_key = 0;

			if (half_key(cell[4]) < threshold)
				continue;
			for (u32 c = 0; c < 80; c++) {
				u32 key = half_key(cls[((c >> 3) * cells + i) * 8 + (c & 7)]);

				if (key > best_key) {
					best_key = key;
					best = c;
				}
			}
			if (best_key < threshold)
				continue;
			if (rows == most) {
				full = 1;
				continue;
			}
			u32 *row = out + 1 + 4 * rows++;

			row[0] = h << 28 | best << 16 | i;
			row[1] = cell[4] | (u32)cls[((best >> 3) * cells + i) * 8 + (best & 7)] << 16;
			row[2] = cell[0] | (u32)cell[1] << 16;
			row[3] = cell[2] | (u32)cell[3] << 16;
		}
	}
	out[0] = rows;
	return full;
}

int main(int argc, char **argv)
{
	u32 table_addr = strtoul(argv[4], 0, 0);
	u32 prog = strtoul(argv[6], 0, 0), n = atoi(argv[7]);
	long bytes = 0, orders = 0, jobs = 0;
	FILE *f;

	cmx = aligned_alloc(64, CMX_SIZE);
	ddr = aligned_alloc(64, DDR_SIZE);
	memset(cmx, 0x5a, CMX_SIZE);
	memset(ddr, 0x5a, DDR_SIZE);
	read_file(argv[1], chip_ptr(strtoul(argv[2], 0, 0), 4));
	read_file(argv[3], chip_ptr(table_addr, 4));
	read_file(argv[5], ddr);	/* the picture is at the start of DDR */

	for (u32 i = 0; i < n; i++) {
		u32 e[4];	/* kind, a, b, c: see run_program() in leon/monitor.c */

		memcpy(e, chip_ptr(prog + 16 * i, 16), 16);
		if (e[0] == 0) {
			long done = run_dma(i, e[1], e[2], e[3], &bytes);

			if (done < 0)
				return 1;
			orders += done;
		} else if (e[0] == 2 && e[2] != 0x10) {
			printf("entry offset %x\n", e[2]);
			return 1;
		} else if (e[0] == 2) {
			for (int s = 0; s < NUM_SHAVES; s++) {
				struct job *j;

				if (!(e[1] >> s & 1))
					continue;
				j = (void *)chip_ptr(e[3] + 64 * s, 64);
				/* a job works in slice 0 or in its own slice */
				if (j->in >> 17 != CMX_BASE >> 17 &&
				    (j->in >> 17) - (CMX_BASE >> 17) != s) {
					printf("job in wrong slice\n");
					return 1;
				}
				j->done = 0;
				work(j);
				jobs++;
				busy[s] = *j;
				busy_mask |= 1u << s;
			}
		} else if (e[0] == 3) {
			busy_mask &= ~e[1];
			for (int s = 0; s < NUM_SHAVES; s++) {
				if (e[1] >> s & 1 &&
				    ((u32 *)chip_ptr(e[3] + 64 * s + 60, 4))[0] != 1) {
					printf("job not done\n");
					return 1;
				}
			}
		} else if (e[0] == 4 && decode_heads(e[1])) {
			printf("decode_heads: more rows than room\n");
			return 1;
		}
		/* kind 1 (wait for DMA): copies are done at once here */
	}

	f = fopen(argv[8], "wb");
	fwrite(ddr, 1, DDR_SIZE, f);
	fclose(f);
	printf("sim: %ld orders, %.1f MB moved, %ld jobs\n", orders, bytes / 1e6, jobs);
	return 0;
}
