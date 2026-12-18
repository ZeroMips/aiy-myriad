// SPDX-License-Identifier: MIT
/**
 * @file memtest.c
 * @brief DDR test on a SHAVE with 16-byte vectors (kit/t_mem.py).
 *
 * The pattern depends on the address and a seed, so a wrong address line
 * shows up as well as a wrong bit.
 */

typedef unsigned int u32;
typedef u32 uint4 __attribute__((ext_vector_type(4)));

/** Test job, 32 bytes. */
struct job {
	u32 addr;	/**< start, 16-byte aligned */
	u32 bytes;
	u32 seed;
	u32 mode;	/**< 0 fill, 1 check, 2 read only (speed), 3 check against
			 *   the inverted pattern (control: everything wrong) */
	u32 bad;	/**< out: wrong words */
	u32 first;	/**< out: address of the first wrong vector */
	u32 xsum;	/**< out: XOR of everything read in mode 2 */
	u32 pad;
};

/** @brief Run the test; returns the marker 0x600D. */
int memtest(struct job *j)
{
	uint4 *p = (uint4 *)j->addr;
	u32 n = j->bytes / 16, addr = j->addr, bad = 0, first = 0;
	uint4 acc = (uint4){ 0, 0, 0, 0 }, offset = (uint4){ 0, 4, 8, 12 };
	u32 mode = j->mode, seed = j->seed;

	if (mode == 3)
		seed = ~seed;
	for (u32 i = 0; i < n; i++, addr += 16) {
		uint4 v = offset + addr;

		v = (v * 0x9E3779B1u) ^ (v >> 7) ^ seed;
		if (mode == 0) {
			p[i] = v;
		} else if (mode == 2) {
			acc ^= p[i];
		} else {
			uint4 d = p[i] ^ v;
			u32 wrong = (d.x != 0) + (d.y != 0) + (d.z != 0) + (d.w != 0);

			if (wrong) {
				if (!bad)
					first = addr;
				bad += wrong;
			}
		}
	}
	j->bad = bad;
	j->first = first;
	j->xsum = acc.x ^ acc.y ^ acc.z ^ acc.w;
	return 0x600D;
}
