// SPDX-License-Identifier: MIT
/**
 * @file macblock.h
 * @brief Multiply-accumulate blocks in inline assembly for 4 output places
 *        (see yolo.c, conv_cell4()); also used by the timing test mact4.c.
 *
 * MAC_PAIR() and MAC_ONE() expect in scope: half8 a0..a3 (partial sums),
 * const half8 *q (input of place 0), int s (stride), int plane (plane size
 * in vectors), const half8 *w (weights), half8 one (all lanes 1).
 */

/**
 * @brief Load vector register @p v from operand @p ptr + @p lo bytes (both
 *        units; @p hi = @p lo + 8, the assembler takes no expressions).
 */
#define LDV(v, ptr, lo, hi)						\
	"LSU0.LDO.64.L " v " " ptr " " #lo				\
	" || LSU1.LDO.64.H " v " " ptr " " #hi "\n\t"

/** @brief Term: input @p x lane @p i times weight register @p w, accumulate with @p op. */
#define TERM(op, x, i, w)						\
	"LSU0.SWZV8 [" #i #i #i #i #i #i #i #i "] || VAU." op ".f16 "	\
	x " " w "\n\t"

/** @brief Block of 1 plane: partial sum @p a, input @p x (weights v0..v7). */
#define BLOCK1(a, x)							\
	"VAU.MACPZ.f16 " a " %[one]\n\t"				\
	TERM("MACPZ", x, 0, "v0") TERM("MACPZ", x, 1, "v1")		\
	TERM("MACP", x, 2, "v2") TERM("MACP", x, 3, "v3")		\
	TERM("MACP", x, 4, "v4") TERM("MACP", x, 5, "v5")		\
	TERM("MACP", x, 6, "v6")					\
	"LSU0.SWZV8 [77777777] || VAU.MACPW.f16 " a " " x " v7\n\t"	\
	"NOP 7\n\t"

/** @brief Block of 2 planes: inputs @p x, @p y (weights v0..v15). */
#define BLOCK2(a, x, y)							\
	"VAU.MACPZ.f16 " a " %[one]\n\t"				\
	TERM("MACPZ", x, 0, "v0") TERM("MACPZ", x, 1, "v1")		\
	TERM("MACP", x, 2, "v2") TERM("MACP", x, 3, "v3")		\
	TERM("MACP", x, 4, "v4") TERM("MACP", x, 5, "v5")		\
	TERM("MACP", x, 6, "v6") TERM("MACP", x, 7, "v7")		\
	TERM("MACP", y, 0, "v8") TERM("MACP", y, 1, "v9")		\
	TERM("MACP", y, 2, "v10") TERM("MACP", y, 3, "v11")		\
	TERM("MACP", y, 4, "v12") TERM("MACP", y, 5, "v13")		\
	TERM("MACP", y, 6, "v14")					\
	"LSU0.SWZV8 [77777777] || VAU.MACPW.f16 " a " " y " v15\n\t"	\
	"NOP 7\n\t"

#define MAC_PAIR()							\
	do {								\
		const half8 *y = q + plane;				\
		__asm__ volatile(					\
			LDV("v16", "%[x0]", 0, 8) LDV("v17", "%[y0]", 0, 8)	\
			LDV("v0", "%[w]", 0, 8) LDV("v1", "%[w]", 16, 24)	\
			LDV("v2", "%[w]", 32, 40) LDV("v3", "%[w]", 48, 56)	\
			LDV("v4", "%[w]", 64, 72) LDV("v5", "%[w]", 80, 88)	\
			LDV("v6", "%[w]", 96, 104) LDV("v7", "%[w]", 112, 120)	\
			LDV("v8", "%[v]", 0, 8) LDV("v9", "%[v]", 16, 24)	\
			LDV("v10", "%[v]", 32, 40) LDV("v11", "%[v]", 48, 56)	\
			LDV("v12", "%[v]", 64, 72) LDV("v13", "%[v]", 80, 88)	\
			LDV("v14", "%[v]", 96, 104) LDV("v15", "%[v]", 112, 120)	\
			LDV("v18", "%[x1]", 0, 8) LDV("v19", "%[y1]", 0, 8)	\
			LDV("v20", "%[x2]", 0, 8) LDV("v21", "%[y2]", 0, 8)	\
			LDV("v22", "%[x3]", 0, 8) LDV("v23", "%[y3]", 0, 8)	\
			"NOP 6\n\t"					\
			BLOCK2("%[a0]", "v16", "v17")			\
			BLOCK2("%[a1]", "v18", "v19")			\
			BLOCK2("%[a2]", "v20", "v21")			\
			BLOCK2("%[a3]", "v22", "v23")			\
			: [a0] "+r"(a0), [a1] "+r"(a1), [a2] "+r"(a2),	\
			  [a3] "+r"(a3)					\
			: [w] "r"(w), [v] "r"(w + 8), [one] "r"(one),	\
			  [x0] "r"(q), [y0] "r"(y),			\
			  [x1] "r"(q + s), [y1] "r"(y + s),		\
			  [x2] "r"(q + 2 * s), [y2] "r"(y + 2 * s),	\
			  [x3] "r"(q + 3 * s), [y3] "r"(y + 3 * s)	\
			: "memory", "v0", "v1", "v2", "v3", "v4", "v5",	\
			  "v6", "v7", "v8", "v9", "v10", "v11", "v12",	\
			  "v13", "v14", "v15", "v16", "v17", "v18",	\
			  "v19", "v20", "v21", "v22", "v23");		\
	} while (0)

#define MAC_ONE()							\
	do {								\
		__asm__ volatile(					\
			LDV("v16", "%[x0]", 0, 8)				\
			LDV("v0", "%[w]", 0, 8) LDV("v1", "%[w]", 16, 24)	\
			LDV("v2", "%[w]", 32, 40) LDV("v3", "%[w]", 48, 56)	\
			LDV("v4", "%[w]", 64, 72) LDV("v5", "%[w]", 80, 88)	\
			LDV("v6", "%[w]", 96, 104) LDV("v7", "%[w]", 112, 120)	\
			LDV("v18", "%[x1]", 0, 8) LDV("v20", "%[x2]", 0, 8)	\
			LDV("v22", "%[x3]", 0, 8)				\
			"NOP 6\n\t"					\
			BLOCK1("%[a0]", "v16") BLOCK1("%[a1]", "v18")	\
			BLOCK1("%[a2]", "v20") BLOCK1("%[a3]", "v22")	\
			: [a0] "+r"(a0), [a1] "+r"(a1), [a2] "+r"(a2),	\
			  [a3] "+r"(a3)					\
			: [w] "r"(w), [one] "r"(one), [x0] "r"(q),	\
			  [x1] "r"(q + s), [x2] "r"(q + 2 * s),		\
			  [x3] "r"(q + 3 * s)				\
			: "memory", "v0", "v1", "v2", "v3", "v4", "v5",	\
			  "v6", "v7", "v16", "v18", "v20", "v22");	\
	} while (0)

