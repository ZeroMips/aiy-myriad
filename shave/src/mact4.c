// SPDX-License-Identifier: MIT
/**
 * @file mact4.c
 * @brief Experiment: cycles of the convolution's multiply-accumulate blocks
 *        (macblock.h), run in a loop on one SHAVE; kit/t_mact4.py times it.
 *
 * @p p words: 0 mode (0 MAC_PAIR, 1 MAC_ONE, 2 empty asm, 3 MAC_LOOP of
 * word 2 pairs), 1 rounds, 3 weight address (0: own, word 64 + 512);
 * inputs and weights from word 64 on, results at words 8..39.
 */

typedef __fp16 half;
typedef half half8 __attribute__((ext_vector_type(8)));
typedef unsigned int u32;

#include "macblock.h"
#include "macloop.h"

int mact4(u32 *p)
{
	const half8 *q = (const half8 *)(p + 64);
	const half8 *w = p[3] ? (const half8 *)p[3] : q + 128;
	int s = 1, plane = 16;
	half8 one = { 1, 1, 1, 1, 1, 1, 1, 1 };
	half8 a0 = q[0], a1 = q[1], a2 = q[2], a3 = q[3];
	half8 *out = (half8 *)(p + 8);

	for (u32 n = p[1]; n; n--) {
		if (p[0] == 0)
			MAC_PAIR();
		else if (p[0] == 1)
			MAC_ONE();
		else if (p[0] == 3)
			MAC_LOOP(p[2]);
		else
			__asm__ volatile("NOP" : "+r"(a0));
	}
	out[0] = a0;
	out[1] = a1;
	out[2] = a2;
	out[3] = a3;
	return 1;
}
