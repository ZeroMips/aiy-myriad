// SPDX-License-Identifier: MIT
/**
 * @file sobel.c
 * @brief Sobel edge filter: |gx| + |gy|, limited to 255.
 *
 * Runs on a SHAVE (8 pixels per step) and on the Pi (kit/pi_sobel.c, plain
 * C) for comparison. src points at the first output row; one row above and
 * one below must exist. The first and last column are set to 0.
 */

typedef unsigned char u8;

/** Filter job. */
struct job {
	const u8 *src;
	u8 *dst;
	int w, h;	/**< size of the output in pixels */
	int repeat;	/**< run this many times (for timing) */
};

#ifdef __shave__
typedef short short8 __attribute__((ext_vector_type(8)));
typedef u8 uchar8 __attribute__((ext_vector_type(8)));
typedef uchar8 uchar8_unaligned __attribute__((aligned(1)));

/** Load 8 pixels from any address, widened to 16 bits. */
static inline short8 load8(const u8 *p)
{
	return __builtin_convertvector(*(const uchar8_unaligned *)p, short8);
}

/** Lane-wise absolute value. */
static inline short8 vabs(short8 x)
{
	short8 m = x >> 15;

	return (x ^ m) - m;
}
#endif

static inline int iabs(int x)
{
	return x < 0 ? -x : x;
}

/** @brief Filter the picture; returns the number of rows done. */
int sobel(struct job *j)
{
	int w = j->w, n = 0;

	for (int r = 0; r < j->repeat; r++) {
		for (int y = 0; y < j->h; y++) {
			const u8 *b = j->src + y * w, *a = b - w, *c = b + w;
			u8 *d = j->dst + y * w;
			int x = 1;

			d[0] = d[w - 1] = 0;
#ifdef __shave__
			for (; x + 8 <= w - 1; x += 8) {
				short8 a0 = load8(a + x - 1), a1 = load8(a + x);
				short8 a2 = load8(a + x + 1);
				short8 b0 = load8(b + x - 1), b2 = load8(b + x + 1);
				short8 c0 = load8(c + x - 1), c1 = load8(c + x);
				short8 c2 = load8(c + x + 1);
				short8 v = vabs((a2 - a0) + ((b2 - b0) << 1) + (c2 - c0)) +
					   vabs((c0 - a0) + ((c1 - a1) << 1) + (c2 - a2));
				short8 m = (255 - v) >> 15;	/* all ones where v > 255 */

				*(uchar8_unaligned *)(d + x) =
					__builtin_convertvector((v & ~m) | (255 & m), uchar8);
			}
#endif
			for (; x < w - 1; x++) {
				int v = iabs(a[x + 1] - a[x - 1] + 2 * (b[x + 1] - b[x - 1]) +
					     c[x + 1] - c[x - 1]) +
					iabs(c[x - 1] - a[x - 1] + 2 * (c[x] - a[x]) +
					     c[x + 1] - a[x + 1]);

				d[x] = v > 255 ? 255 : v;
			}
			n++;
		}
	}
	return n;
}
