// SPDX-License-Identifier: MIT
/**
 * @file net.c
 * @brief Small digit network (MNIST) in 32-bit floats, channels last.
 *
 * 28x28 -> conv 5x5 stride 2 (12) -> ReLU -> conv 3x3 stride 2 (20) -> ReLU
 * -> dense (10, padded to 12).
 *
 * Weights (host/train.py): conv1[5][5][1][12] bias[12], conv2[3][3][12][20]
 * bias[20], dense[980][12] bias[12].
 *
 * Built for the SHAVE with 4-float vectors, and with -DSCALAR as plain C
 * for the reference on the host or the Pi (host/refnet.c).
 */

typedef unsigned char u8;

/** Network job. */
struct job {
	const u8 *img;	/**< n pictures of 28x28 bytes */
	const float *w;	/**< weights, see above */
	float *out;	/**< 12 outputs per picture */
	float *tmp;	/**< scratch for the layers */
	int n;		/**< number of pictures */
	int repeat;	/**< run this many times (for timing) */
};

#ifdef SCALAR
typedef struct {
	float v[4];
} float4;

/** acc += w[0..3] * x */
static inline void mac(float4 *acc, const float *w, float x)
{
	for (int i = 0; i < 4; i++)
		acc->v[i] += w[i] * x;
}

static inline float4 load(const float *p)
{
	float4 r;

	for (int i = 0; i < 4; i++)
		r.v[i] = p[i];
	return r;
}

/** Store 4 values, with ReLU if @p relu. */
static inline void store(float *p, float4 a, int relu)
{
	for (int i = 0; i < 4; i++)
		p[i] = relu && !(a.v[i] > 0) ? 0 : a.v[i];
}
#else
typedef float float4 __attribute__((ext_vector_type(4)));
typedef int int4 __attribute__((ext_vector_type(4)));

static inline void mac(float4 *acc, const float *w, float x)
{
	*acc += *(const float4 *)w * (float4){ x, x, x, x };
}

static inline float4 load(const float *p)
{
	return *(const float4 *)p;
}

static inline void store(float *p, float4 a, int relu)
{
	if (relu)
		a = (float4)((int4)a & (a > (float4){ 0, 0, 0, 0 }));
	*(float4 *)p = a;
}
#endif

/**
 * @brief Convolution with stride 2 and ReLU.
 *
 * @param in  padded input, iw x iw x ci
 * @param iw  input width
 * @param ci  input channels
 * @param k   kernel size
 * @param w   weights [k][k][ci][4 * nv], then the bias
 * @param out output, ow x ow x 4 * nv, in a field of width os
 * @param ow  output width
 * @param os  output row length in places
 * @param nv  output channels / 4
 */
static inline __attribute__((always_inline))
void conv(const float *in, int iw, int ci, int k, const float *w, float *out,
	  int ow, int os, int nv)
{
	int co = 4 * nv;
	const float *bias = w + k * k * ci * co;

	for (int y = 0; y < ow; y++) {
		for (int x = 0; x < ow; x++) {
			float4 acc[5];
			const float *q = w;

			for (int v = 0; v < nv; v++)
				acc[v] = load(bias + 4 * v);
			for (int j = 0; j < k; j++) {
				const float *p = in + ((2 * y + j) * iw + 2 * x) * ci;

				for (int i = 0; i < k * ci; i++, q += co) {
					float s = p[i];

					for (int v = 0; v < nv; v++)
						mac(&acc[v], q + 4 * v, s);
				}
			}
			for (int v = 0; v < nv; v++)
				store(out + (y * os + x) * co + 4 * v, acc[v], 1);
		}
	}
}

/** @brief Run the network on j->n pictures; returns n. */
int net(struct job *j)
{
	float *a0 = j->tmp;		/* 32x32 padded input */
	float *a1 = a0 + 32 * 32;	/* 16x16x12, padded output of layer 1 */
	float *a2 = a1 + 16 * 16 * 12;	/* 7x7x20 */
	const float *w1 = j->w, *w2 = w1 + 312, *w3 = w2 + 2180;

	for (int i = 0; i < 32 * 32 + 16 * 16 * 12; i++)
		a0[i] = 0;
	for (int r = 0; r < j->repeat; r++) {
		for (int m = 0; m < j->n; m++) {
			const u8 *p = j->img + 784 * m;
			float *o = j->out + 12 * m;
			float4 s[3];

			for (int y = 0; y < 28; y++)
				for (int x = 0; x < 28; x++)
					a0[(y + 2) * 32 + x + 2] =
						(float)p[y * 28 + x] * 0.00390625f;
			conv(a0, 32, 1, 5, w1, a1 + (16 + 1) * 12, 14, 16, 3);
			conv(a1, 16, 12, 3, w2, a2, 7, 7, 5);
			for (int v = 0; v < 3; v++)
				s[v] = load(w3 + 980 * 12 + 4 * v);
			for (int i = 0; i < 980; i++)
				for (int v = 0; v < 3; v++)
					mac(&s[v], w3 + 12 * i + 4 * v, a2[i]);
			for (int v = 0; v < 3; v++)
				store(o + 4 * v, s[v], 0);
		}
	}
	return j->n;
}
