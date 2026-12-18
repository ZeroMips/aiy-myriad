// SPDX-License-Identifier: MIT
/**
 * @file f1.c
 * @brief The first function run on a SHAVE: no branches, so no linker needed.
 *
 * f1(10) = (700 + 3) ^ 0x5A5A = 0x58E5.
 */

/** @brief (7 n^2 + 3) XOR 0x5A5A. */
int f1(int n)
{
	return (n * n * 7 + 3) ^ 0x5A5A;
}
