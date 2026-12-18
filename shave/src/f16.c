// SPDX-License-Identifier: MIT
/**
 * @file f16.c
 * @brief Experiment: 16-bit float type "half" for an inner loop.
 *
 * Kept as a record of what was tried before __fp16 with
 * -fnative-half-type (see yolo.c).
 * The compiler does not know the type "half", so this file does not build.
 */

typedef half half8 __attribute__((ext_vector_type(8)));

/**
 * @brief 4 places x 8 channels x 64 inputs multiply-accumulate.
 *
 * @param p p[0..] inputs (4 vectors per step), p[8..11] accumulators,
 *          p[32..] weights (8 vectors per step)
 * @return 1
 */
int f16t(half8 *p)
{
	half8 a0 = p[8], a1 = p[9], a2 = p[10], a3 = p[11];
	const half8 *w = p + 32;
	const half8 *in = p;

	for (int c = 0; c < 64; c++) {
		half8 x0 = in[0], x1 = in[1], x2 = in[2], x3 = in[3];

		in += 4;
#define STEP(i)                     \
	{                           \
		half8 v = w[i];     \
		a0 += v * x0.s##i;  \
		a1 += v * x1.s##i;  \
		a2 += v * x2.s##i;  \
		a3 += v * x3.s##i;  \
	}
		STEP(0) STEP(1) STEP(2) STEP(3)
		STEP(4) STEP(5) STEP(6) STEP(7)
#undef STEP
		w += 8;
	}
	p[8] = a0;
	p[9] = a1;
	p[10] = a2;
	p[11] = a3;
	return 1;
}
