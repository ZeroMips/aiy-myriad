// SPDX-License-Identifier: MIT
/**
 * @file mact.c
 * @brief Experiment: the vector unit's multiply-accumulate instructions
 *        (VAU.MACPZ/MACP/MACPW.f16), which the compiler never emits.
 *
 * Run by kit/t_mact.py. Layout of the argument area @p p (16-byte vectors):
 * word 0 mode, word 1 repeat count; p[4..11] a, p[12..19] b, results from
 * p[20].
 *
 * Modes:
 * - 0: rounding. p[20] = a0*b0 + ... + a7*b7 with MACPZ, 6 x MACP, MACPW
 *   back to back; p[21] the same with NOP 3 between the instructions;
 *   p[22] = MACPZ(a0,b0), MACPZ(a1,b1), MACPW(a2,b2): does MACPZ restart
 *   the one accumulator?
 * - 1: speed. 64 back-to-back MACP per round, word 1 rounds.
 * - 2: speed. 64 VAU.MUL.f16 per round, word 1 rounds.
 * - 3: spacing. p[20 + k] = the 8-term sum with NOP k between the
 *   instructions (k = 0, 1, 2); with products 2^i (kit/t_mact.py) each
 *   result shows which terms reached the accumulator.
 */

typedef __fp16 half8 __attribute__((ext_vector_type(8)));
typedef unsigned int u32;

#define R8(x) x x x x x x x x

/** The 8-term sum with @p gap between the instructions (a string). */
#define SUM8(gap, out)							\
	__asm__ volatile("VAU.MACPZ.f16 %1 %9\n\t" gap			\
			 "VAU.MACP.f16 %2 %10\n\t" gap			\
			 "VAU.MACP.f16 %3 %11\n\t" gap			\
			 "VAU.MACP.f16 %4 %12\n\t" gap			\
			 "VAU.MACP.f16 %5 %13\n\t" gap			\
			 "VAU.MACP.f16 %6 %14\n\t" gap			\
			 "VAU.MACP.f16 %7 %15\n\t" gap			\
			 "VAU.MACPW.f16 %0 %8 %16\n\t"			\
			 "NOP 6"						\
			 : "=r"(out)						\
			 : "r"(a0), "r"(a1), "r"(a2), "r"(a3), "r"(a4),	\
			   "r"(a5), "r"(a6), "r"(a7), "r"(b0), "r"(b1),	\
			   "r"(b2), "r"(b3), "r"(b4), "r"(b5), "r"(b6),	\
			   "r"(b7))

int mact(half8 *p)
{
	u32 *w = (u32 *)p;
	half8 *a = p + 4, *b = p + 12;
	half8 a0 = a[0], a1 = a[1], a2 = a[2], a3 = a[3];
	half8 a4 = a[4], a5 = a[5], a6 = a[6], a7 = a[7];
	half8 b0 = b[0], b1 = b[1], b2 = b[2], b3 = b[3];
	half8 b4 = b[4], b5 = b[5], b6 = b[6], b7 = b[7];
	half8 r, r2, r3;

	if (w[0] == 0) {
		__asm__ volatile("VAU.MACPZ.f16 %1 %9\n\t"
				 "VAU.MACP.f16 %2 %10\n\t"
				 "VAU.MACP.f16 %3 %11\n\t"
				 "VAU.MACP.f16 %4 %12\n\t"
				 "VAU.MACP.f16 %5 %13\n\t"
				 "VAU.MACP.f16 %6 %14\n\t"
				 "VAU.MACP.f16 %7 %15\n\t"
				 "VAU.MACPW.f16 %0 %8 %16\n\t"
				 "NOP 6"
				 : "=r"(r)
				 : "r"(a0), "r"(a1), "r"(a2), "r"(a3), "r"(a4),
				   "r"(a5), "r"(a6), "r"(a7), "r"(b0), "r"(b1),
				   "r"(b2), "r"(b3), "r"(b4), "r"(b5), "r"(b6),
				   "r"(b7));
		__asm__ volatile("VAU.MACPZ.f16 %1 %9\n\tNOP 3\n\t"
				 "VAU.MACP.f16 %2 %10\n\tNOP 3\n\t"
				 "VAU.MACP.f16 %3 %11\n\tNOP 3\n\t"
				 "VAU.MACP.f16 %4 %12\n\tNOP 3\n\t"
				 "VAU.MACP.f16 %5 %13\n\tNOP 3\n\t"
				 "VAU.MACP.f16 %6 %14\n\tNOP 3\n\t"
				 "VAU.MACP.f16 %7 %15\n\tNOP 3\n\t"
				 "VAU.MACPW.f16 %0 %8 %16\n\t"
				 "NOP 6"
				 : "=r"(r2)
				 : "r"(a0), "r"(a1), "r"(a2), "r"(a3), "r"(a4),
				   "r"(a5), "r"(a6), "r"(a7), "r"(b0), "r"(b1),
				   "r"(b2), "r"(b3), "r"(b4), "r"(b5), "r"(b6),
				   "r"(b7));
		__asm__ volatile("VAU.MACPZ.f16 %1 %4\n\t"
				 "VAU.MACPZ.f16 %2 %5\n\t"
				 "VAU.MACPW.f16 %0 %3 %6\n\t"
				 "NOP 6"
				 : "=r"(r3)
				 : "r"(a0), "r"(a1), "r"(a2), "r"(b0), "r"(b1),
				   "r"(b2));
		p[20] = r;
		p[21] = r2;
		p[22] = r3;
	} else if (w[0] == 3) {
		SUM8("", r);
		SUM8("NOP\n\t", r2);
		SUM8("NOP 2\n\t", r3);
		p[20] = r;
		p[21] = r2;
		p[22] = r3;
	} else if (w[0] == 1) {
		for (u32 n = w[1]; n; n--)
			__asm__ volatile("VAU.MACPZ.f16 %0 %1\n\t"
					 R8(R8("VAU.MACP.f16 %0 %1\n\t"))
					 : : "r"(a0), "r"(b0));
	} else {
		for (u32 n = w[1]; n; n--)
			__asm__ volatile(R8(R8("VAU.MUL.f16 %0 %1 %2\n\t"))
					 : "=r"(r) : "r"(a0), "r"(b0));
	}
	return 1;
}
