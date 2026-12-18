// SPDX-License-Identifier: MIT
/**
 * @file pi_sobel.c
 * @brief The Sobel filter of shave/src/sobel.c on the Pi Zero itself, for
 *        comparison with the SHAVEs.
 *
 * Reads pic.raw (320x242 grey) and ref.raw (320x240 expected result).
 * Run on the kit after kit/t_sobel.py, with sobel.c copied next to it:
 * ./kit.sh "t_sobel.py; gcc -O3 -o pi_sobel pi_sobel.c && ./pi_sobel" \
 *     build/{sobel.prog,pic.raw,ref.raw} kit/pi_sobel.c shave/src/sobel.c
 */
#include <stdio.h>
#include <time.h>
#include "sobel.c"

int main(void)
{
	static u8 pic[320 * 242], ref[320 * 240], out[320 * 240];
	struct job j = { pic + 320, out, 320, 240, 200 };
	struct timespec t0, t1;
	FILE *f;
	int same = 0;

	f = fopen("pic.raw", "rb");
	fread(pic, 1, sizeof(pic), f);
	f = fopen("ref.raw", "rb");
	fread(ref, 1, sizeof(ref), f);

	clock_gettime(CLOCK_MONOTONIC, &t0);
	sobel(&j);
	clock_gettime(CLOCK_MONOTONIC, &t1);

	for (int i = 0; i < 320 * 240; i++)
		same += out[i] == ref[i];
	printf("Pi Zero itself (gcc -O3): %d of 76800 equal, %.3f ms per picture\n", same,
	       ((t1.tv_sec - t0.tv_sec) * 1e3 + (t1.tv_nsec - t0.tv_nsec) / 1e6) / 200);
}
