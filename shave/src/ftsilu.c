// SPDX-License-Identifier: MIT
/**
 * @file ftsilu.c
 * @brief Runs silu() of yolo.c over given inputs (kit/t_silu.py).
 *
 * Compared with host/ftsilu.c for all 65536 inputs.
 */
#include "yolo.c"

/** Inputs and results, n vectors each. */
struct silu_job {
	half8 *x, *y;
	int n;
};

/** @brief y = SiLU(x); returns n. */
int fts(struct silu_job *a)
{
	for (int i = 0; i < a->n; i++)
		a->y[i] = silu(a->x[i]);
	return a->n;
}
