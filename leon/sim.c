// SPDX-License-Identifier: MIT
/**
 * @file sim.c
 * @brief Runs shave1.c on the host against a fake chip, to check the
 *        program logic before it went to the real chip.
 *
 * Usage: sim MODE
 * - 0: normal run, prints every register write
 * - 1: the power island never reports "on"
 * - 2: the SHAVE never stops
 * - 3: the SHAVE gives a wrong result
 * - 4: the SHAVE stops for another reason
 * Prints the result code shave1.c reports.
 *
 * Build: gcc -o sim leon/sim.c
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define SIM
#include "shave1.c"

/** Fake register file: address/value pairs. */
static struct {
	u32 addr, val;
} regs[256];
static int nregs, mode;

/** @brief The fake register at @p addr, created as 0 on first use. */
static u32 *reg(u32 addr)
{
	for (int i = 0; i < nregs; i++)
		if (regs[i].addr == addr)
			return &regs[i].val;
	regs[nregs].addr = addr;
	regs[nregs].val = 0;
	return &regs[nregs++].val;
}

u32 reg_read(u32 addr)
{
	return *reg(addr);
}

/** @brief Store a register write and play the chip's reaction. */
void reg_write(u32 addr, u32 val)
{
	if (!mode)
		printf("  0x%08x <- 0x%08x\n", addr, val);
	*reg(addr) = val;
	/* island switched on: report it, except in mode 1 */
	if (addr == PWR + 0x24 && (val & 8) && mode != 1)
		*reg(PWR + 0x2c) |= 8;
	/* SHAVE started: compute f1(i18) and stop, except in mode 2 */
	if (addr == S0 + 0x1000 && val == 0x800 && mode != 2) {
		u32 x = *reg(S0 + 0x11c8);

		*reg(S0 + 0x11c8) = (x * x * 7 + 3) ^ 0x5A5A ^ (mode == 3);
		*reg(S0 + 0x1004) |= 1;
		*reg(S0 + 0x105c) = 0x1000 | ((mode == 4 ? 3 : 31) << 13);
	}
}

void delay(u32 n)
{
}

void done(int code)
{
	printf("mode %d -> code %d\n", mode, code);
	exit(0);
}

int main(int argc, char **argv)
{
	mode = atoi(argv[1]);
	/* power and clock registers as the boot ROM leaves them */
	*reg(PWR + 0x20) = 0x7ff8;
	*reg(PWR + 0x24) = *reg(PWR + 0x28) = 0xf8007;
	*reg(PWR + 0x2c) = 0xff6f8007;
	*reg(SCK + 0x50) = 0xfff;
	run();
}
