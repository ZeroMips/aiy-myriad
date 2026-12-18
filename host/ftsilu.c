// SPDX-License-Identifier: MIT
/**
 * @file ftsilu.c
 * @brief SiLU of yolo.c (host build) for all 65536 16-bit inputs.
 *
 * Writes the 65536 results as 16-bit floats to stdout, to compare with the
 * chip (kit/t_silu.py). Build with -DHOST like host/sim.c.
 */
#include <stdio.h>
#include "../shave/src/yolo.c"

unsigned char *cmx;

int main(void)
{
	static unsigned short x[65536], y[65536];

	for (int i = 0; i < 65536; i++)
		x[i] = i;
	for (int i = 0; i < 8192; i++)
		((half8 *)y)[i] = silu(((half8 *)x)[i]);
	fwrite(y, 2, 65536, stdout);
	return 0;
}
