// SPDX-License-Identifier: MIT
/**
 * @file test.c
 * @brief Tiny self-contained compiler test: known answer, no libraries.
 */

/** @brief Sum of i^2 for i = 1..n, XOR 0x5A5A (same as sq()). */
int shave_test(int n)
{
	int sum = 0;

	for (int i = 1; i <= n; i++)
		sum += i * i;
	return sum ^ 0x5A5A;
}

typedef float float4 __attribute__((ext_vector_type(4)));

/** @brief y[i] += x[i] * k for n vectors of 4 floats. */
void shave_mac(float4 *restrict y, const float4 *restrict x, float4 k, int n)
{
	for (int i = 0; i < n; i++)
		y[i] += x[i] * k;
}
