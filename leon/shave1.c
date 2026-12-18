// SPDX-License-Identifier: MIT
/**
 * @file shave1.c
 * @brief Very first LEON control program: power up SHAVE 0, run f1(ARG),
 *        and report the outcome through the length of a delay before the
 *        chip resets itself.
 *
 * There was no data channel yet: the Pi measured how long the chip stayed
 * up. Result code c gives a delay of c << 25 loops (about c/5 seconds):
 * 1 correct, 3 wrong result, 5 stopped for another reason, 7 never
 * stopped, 9 no power. Superseded by dump1.c and the SPI monitor.
 *
 * The register sequence follows Google's firmware (power_on 0x80406a20,
 * halt/reset 0x80409ec0, Shave::Start 0x80188114).
 *
 * Build options (host/mkshave.py): ARG, WANT (expected result), FORCE
 * (report a fixed code), NOPRE, DIAG, DIAG2, REASON (diagnostics, see
 * below). With SIM the file is included by sim.c and runs on the host.
 */

typedef unsigned int u32;

#ifdef SIM
u32 reg_read(u32 addr);
void reg_write(u32 addr, u32 val);
void delay(u32 n);
void done(int code);
#else
static inline u32 reg_read(u32 addr)
{
	return *(volatile u32 *)addr;
}

static inline void reg_write(u32 addr, u32 val)
{
	*(volatile u32 *)addr = val;
}

/*
 * A separate function on purpose: inlined, the compiler kept comparison
 * flags across the loop (the clobber was ignored).
 */
__attribute__((noinline, section(".text.start"))) void delay(u32 n);

/** @brief Report @p code by the time until the chip resets itself. */
static inline __attribute__((always_inline, noreturn)) void done(int code)
{
	delay((u32)code << 25);
	reg_write(0x10F00020, 0);
	for (;;) {
	}
}
#endif

#ifndef ARG
#define ARG 10
#endif
#ifndef WANT
#define WANT 0x58E5	/* f1(10) */
#endif

#define PWR	0x20EF0000	/* power islands */
#define CPR	0x10F00000	/* clocks and resets */
#define SCK	0x20FC0000	/* SHAVE group clocks and resets */
#define S0	0x20F00000	/* SHAVE 0 registers */
#define ISLAND	8u		/* power island 3 = SHAVE 0 */
#define UPA	0x8000u		/* CPR clock bit 15 that power_on uses for this island */
#define CODE	0x701C0000u	/* f1 */
#define HALT	0x701C1000u	/* stop stub */
#define STACK	0x701D0000u

#ifdef SIM
void run(void)
#else
__attribute__((noreturn, section(".text.start"))) void cmain(void)
#endif
{
	u32 i, r0;

#ifdef FORCE
	done(FORCE);
#endif
	/* read but unused: left over from an early diagnostic */
	u32 c0 = reg_read(CPR + 0), c1 = reg_read(CPR + 4);

#ifndef NOPRE
	/* clocks the SHAVE group depends on (Google: device action for domain 2, 0x8040662c) */
	reg_write(CPR + 8, 0xA005004E);
	reg_write(CPR + 0xc, 0xC0);
	delay(64);
#endif
	/* power island on */
	reg_write(SCK + 0x58, 1);	/* SHAVE 0 clock off */
	delay(64);
	reg_write(CPR + 0x28, UPA);
	reg_write(CPR + 0x2c, 0);
	delay(64);
	reg_write(PWR + 0x28, reg_read(PWR + 0x28) | ISLAND);
	delay(400);
	reg_write(PWR + 0x24, reg_read(PWR + 0x24) | ISLAND);
	for (i = 0; !(reg_read(PWR + 0x2c) & ISLAND); i++)
		if (i > 20000)
			done(9);
	reg_write(CPR + 8, UPA);
	reg_write(CPR + 0xc, 0);
	delay(64);
	reg_write(CPR + 0x10, reg_read(CPR + 0x10) & ~UPA);
	reg_write(CPR + 0x10, reg_read(CPR + 0x10) | UPA);
	reg_write(CPR + 0x14, reg_read(CPR + 0x14));
	delay(64);
	reg_write(SCK + 0x54, 0xfffff000);
	delay(64);
	/* reset pulse for the whole group, like Google at 0x8010ab34 */
	r0 = reg_read(SCK + 0x50);
	reg_write(SCK + 0x50, r0 & ~1u);
	delay(64);
	reg_write(SCK + 0x50, 0xffffffff);
	delay(64);
	(void)c0;
	(void)c1;
	reg_write(SCK + 0x54, 0xfffff001);	/* SHAVE 0 clock on */
	delay(64);
	reg_write(PWR + 0x20, reg_read(PWR + 0x20) & ~ISLAND);	/* isolation off */
	delay(64);

	/* halt and reset the core */
	reg_write(S0 + 0x1000, 0x804);
	for (i = 0; reg_read(S0 + 0x6010) & 1; i++)
		if (i > 20000)
			done(9);
	reg_write(S0 + 0, 0xffffffea);
	reg_write(S0 + 0x1058, 0x2aa);
	reg_write(S0 + 0, 0xffffffd7);
	delay(64);
#ifdef DIAG
	/* 1 + 2 * (reset bit was already released) + 4 * (register i18 keeps a value) */
	i = 1;
	if (r0 & 1)
		i += 2;
	reg_write(S0 + 0x1000, 0x804);
	reg_write(S0 + 0x11c8, 0x1234ABCD);
	if (reg_read(S0 + 0x11c8) == 0x1234ABCD) {
		reg_write(S0 + 0x11c8, 0x55AA00FF);
		if (reg_read(S0 + 0x11c8) == 0x55AA00FF)
			i += 4;
	}
	done(i);
#endif
	/* caches bypassed, windows unused */
	reg_write(S0 + 0x24, 0);
	reg_write(S0 + 0x7000, 0);
	reg_write(S0 + 0x20, 0);
	reg_write(S0 + 0x6000, 0x20);
	delay(64);
	/* registers and start */
	reg_write(S0 + 0x1000, 0x804);
	reg_write(S0 + 0x11cc, STACK - 16);	/* i19 stack */
	reg_write(S0 + 0x11f8, HALT);		/* i30 return address */
	reg_write(S0 + 0x11c8, ARG);		/* i18 argument */
	reg_write(S0 + 0x1010, 0xffffffff);	/* clear status */
	i = reg_read(S0 + 0x1000);
	reg_write(S0 + 0x1024, CODE);
	reg_write(S0 + 0x1000, i & ~4u);
	delay(64);
#ifdef DIAG2
	/*
	 * 7 stopped by itself with the right result, 9 stopped by itself
	 * with another result; not stopped: 1 right result in i18 anyway,
	 * 3 i18 unchanged (nothing executed), 5 i18 something else.
	 */
	for (i = 0; i < 20000; i++)
		if ((reg_read(S0 + 0x1004) & 1) || (reg_read(S0 + 0x105c) & 0x1000))
			break;
	r0 = reg_read(S0 + 0x11c8);
	reg_write(S0 + 0x1000, 0x804);
	delay(64);
	if (i == 20000)
		r0 = reg_read(S0 + 0x11c8);
#ifdef REASON
	/*
	 * Halt register 0x105c: 1 halt bit 12 clear, 3 reason 0,
	 * 5 reason 1..15, 7 reason 16..30, 9 reason 31.
	 */
	i = reg_read(S0 + 0x105c);
	if (!(i & 0x1000))
		done(1);
	i = (i >> 13) & 31;
	done(i == 0 ? 3 : i < 16 ? 5 : i < 31 ? 7 : 9);
#endif
	if (i < 20000)
		done(r0 == WANT ? 7 : 9);
	done(r0 == WANT ? 1 : r0 == ARG ? 3 : 5);
#endif
	/* wait for BRU.SWIH 0x1f */
	for (i = 0; !(reg_read(S0 + 0x1004) & 1) && !(reg_read(S0 + 0x105c) & 0x1000); i++) {
		if (i > 20000) {
			reg_write(S0 + 0x1000, 0x804);
			done(7);
		}
	}
	delay(64);
	if (((reg_read(S0 + 0x105c) >> 13) & 31) != 0x1f)
		done(5);
	done(reg_read(S0 + 0x11c8) == WANT ? 1 : 3);
}

#ifndef SIM
void delay(u32 n)
{
	__asm__ volatile("1: subcc %0,1,%0\n bne 1b\n nop\n" : "+r"(n) : : "memory");
}
#endif
