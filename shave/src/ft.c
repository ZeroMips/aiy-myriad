// SPDX-License-Identifier: MIT
/**
 * @file ft.c
 * @brief Measures the SHAVE's 16-bit float rounding (kit/t_ft.py).
 *
 * The results showed the flush-to-zero rule modelled in yolo.c.
 */

typedef __fp16 half8 __attribute__((ext_vector_type(8)));

/** Inputs and results, n vectors each. */
struct ft_job {
	half8 *x, *y;
	half8 *mul;	/**< x * y */
	half8 *sum;	/**< x + y */
	half8 *fma;	/**< x * y + sum */
	int n;
};

/** @brief Fill mul, sum and fma from x and y; returns n. */
int ft(struct ft_job *a)
{
	for (int i = 0; i < a->n; i++) {
		a->mul[i] = a->x[i] * a->y[i];
		a->sum[i] = a->x[i] + a->y[i];
		a->fma[i] = a->x[i] * a->y[i] + a->sum[i];
	}
	return a->n;
}
