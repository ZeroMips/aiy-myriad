// SPDX-License-Identifier: MIT
/**
 * @file mac.c
 * @brief First vector test: y[i] += x[i] * k for 4 vectors of 4 floats.
 *
 * All data is in one block; checked bit for bit against float32 on the host
 * (host/vec.py).
 */

typedef float float4 __attribute__((ext_vector_type(4)));

/** Data block, at a fixed address in CMX. */
struct job {
	float4 y[4];	/**< in and out */
	float4 x[4];
	float4 k;
};

/** @brief y[i] += x[i] * k; returns the marker 0x600D. */
int mac(struct job *p)
{
	float4 k = p->k;

	p->y[0] += p->x[0] * k;
	p->y[1] += p->x[1] * k;
	p->y[2] += p->x[2] * k;
	p->y[3] += p->x[3] * k;
	return 0x600D;
}
