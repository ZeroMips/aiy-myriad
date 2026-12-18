// SPDX-License-Identifier: MIT
/**
 * @file rx.c
 * @brief Records level changes of GPIO 13 on the Pi (the chip's pulse wire).
 *
 * Used by the first experiments, before the SPI monitor: the LEON sent its
 * results as pulses (see leon/dump1.c). Prints one line "time_ns level"
 * per change. Stops after the given number of seconds, or 1.5 s after the
 * last change once more than 200 changes were seen.
 *
 * Usage: rx SECONDS
 */
#include <stdio.h>
#include <stdlib.h>
#include <fcntl.h>
#include <sched.h>
#include <time.h>
#include <sys/mman.h>

#define MAX_EDGES 200000

/** Monotonic time in nanoseconds. */
static long long now(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec * 1000000000LL + t.tv_nsec;
}

int main(int argc, char **argv)
{
	int fd = open("/dev/gpiomem", O_RDONLY | O_SYNC);
	volatile unsigned int *gpio = mmap(0, 4096, PROT_READ, MAP_SHARED, fd, 0);
	static struct {
		long long t;
		int level;
	} e[MAX_EDGES];
	int n = 0, level;
	struct sched_param prio = { .sched_priority = 50 };
	long long duration, quiet = 1500000000LL, t0, last;

	if (gpio == MAP_FAILED)
		return 1;
	level = (gpio[13] >> 13) & 1;	/* GPLEV0, bit 13 */
	duration = atof(argv[1]) * 1e9;
	t0 = now();
	last = t0;
	e[n].t = t0;
	e[n++].level = level;

	for (;;) {
		int k = (gpio[13] >> 13) & 1;
		long long t = now();

		if (k != level) {
			/* real time only once the chip talks, so the start stays responsive */
			if (n == 2)
				sched_setscheduler(0, SCHED_FIFO, &prio);
			level = k;
			e[n].t = t;
			e[n++].level = level;
			last = t;
			if (n >= MAX_EDGES)
				break;
		}
		if (t - t0 > duration || (n > 200 && t - last > quiet))
			break;
		if (n < 3) {
			struct timespec s = { 0, 20000 };

			nanosleep(&s, 0);
		}
	}
	for (int i = 0; i < n; i++)
		printf("%lld %d\n", e[i].t - t0, e[i].level);
	return 0;
}
