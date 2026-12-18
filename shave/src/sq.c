// SPDX-License-Identifier: MIT
/**
 * @file sq.c
 * @brief Test function with a loop: sum of squares.
 *
 * sq(10) = 385 ^ 0x5A5A = 0x5BDB.
 */

/** @brief Sum of i^2 for i = 1..n, XOR 0x5A5A. */
int sq(int n)
{
	int sum = 0;

	for (int i = 1; i <= n; i++)
		sum += i * i;
	return sum ^ 0x5A5A;
}
