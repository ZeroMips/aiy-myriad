// SPDX-License-Identifier: MIT
/**
 * @file refnet.c
 * @brief Reference for the digit network: the same net.c, scalar, on the
 *        host or the Pi.
 *
 * Reads w.bin (weights), img.bin and lab.bin (MNIST test pictures and
 * labels) from the current folder, prints accuracy and time, and writes
 * the outputs to ref.bin. Build without fused multiply-add
 * (-ffp-contract=off), so the results match the SHAVE bit for bit.
 *
 * Usage: refnet [pictures [x]]   (a second argument: don't write ref.bin)
 */
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#define SCALAR
#include "net.c"

static float weights[14264], tmp[9000], out[120000];
static u8 pictures[7840000], labels[10000];

/** @brief Read exactly @p n bytes of a file, or exit. */
static void read_file(const char *name, void *p, size_t n)
{
	FILE *f = fopen(name, "rb");

	if (!f || fread(p, 1, n, f) != n) {
		puts(name);
		exit(1);
	}
	fclose(f);
}

int main(int argc, char **argv)
{
	int n = argc > 1 ? atoi(argv[1]) : 10000, right = 0;
	struct job j = { pictures, weights, out, tmp, n, 1 };
	struct timespec t0, t1;

	read_file("w.bin", weights, sizeof(weights));
	read_file("img.bin", pictures, 784 * n);
	read_file("lab.bin", labels, n);

	clock_gettime(CLOCK_MONOTONIC, &t0);
	net(&j);
	clock_gettime(CLOCK_MONOTONIC, &t1);

	for (int m = 0; m < n; m++) {
		int best = 0;

		for (int i = 1; i < 10; i++)
			if (out[12 * m + i] > out[12 * m + best])
				best = i;
		right += best == labels[m];
	}
	printf("reference: %d of %d right, %.3f ms per digit\n", right, n,
	       ((t1.tv_sec - t0.tv_sec) * 1e3 + (t1.tv_nsec - t0.tv_nsec) / 1e6) / n);
	if (argc < 3) {
		FILE *f = fopen("ref.bin", "wb");

		fwrite(out, 4, 12 * n, f);
		fclose(f);
	}
}
