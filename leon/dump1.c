// SPDX-License-Identifier: MIT
/**
 * @file dump1.c
 * @brief First LEON program with a data channel: starts SHAVE 0 and reports
 *        registers on the pulse wire.
 *
 * Before the SPI monitor existed, results went out as pulses on chip
 * GPIO 1 (= GPIO 13 on the Pi), recorded by kit/rx.c and decoded by
 * host/dec.py:
 * - bit 0 = short low, bit 1 = long low, a short high in between;
 * - frame: 0xC0DE0000 | tag, count, words..., XOR of the words.
 *
 * The program powers up SHAVE 0, loads registers, runs the function at
 * CODE and reports system and SHAVE registers at each step (tags 1-7, 8 =
 * result data if DATA is defined). Then the chip resets itself.
 *
 * Build options (host/mkdump.py): CODE, ARG, DATA, RSTCLK, RSTALL.
 */

typedef unsigned int u32;

static inline u32 reg_read(u32 addr)
{
	return *(volatile u32 *)addr;
}

static inline void reg_write(u32 addr, u32 val)
{
	*(volatile u32 *)addr = val;
}

/** Pulse time unit in delay loops. */
#define T 2000u

#define BOOT_TEXT __attribute__((noinline, section(".text.start")))

#define PWR	0x20EF0000u	/* power islands */
#define CPR	0x10F00000u	/* clocks and resets */
#define SCK	0x20FC0000u	/* SHAVE group clocks and resets */
#define S0	0x20F00000u	/* SHAVE 0 registers */
#define ISLAND	8u		/* power island 3 = SHAVE 0 */
#define UPA	0x8000u		/* CPR clock bit 15, used by Google's power_on */

#ifndef CODE
#define CODE 0x701C0000u	/* SHAVE function */
#endif
#define HALT (CODE + 0x1000u)	/* stop stub: BRU.SWIH 0x1f */
#define STACK (CODE + 0x10000u)
#ifndef ARG
#define ARG 10
#endif

BOOT_TEXT void delay(u32 n);
BOOT_TEXT void put(u32 word);
BOOT_TEXT void report_shave(u32 tag);
BOOT_TEXT void report_system(u32 tag);
BOOT_TEXT void dump_main(void);

/* Entry point: own stack below 0x701E6000, then into C. */
__asm__(".section .text.start,\"ax\"\n"
	".globl cmain\n"
	"cmain:\n"
	" sethi 0x1c0798, %sp\n"
	" ba dump_main\n"
	" nop\n");

/** @brief Send one word on the pulse wire, high bit first. */
BOOT_TEXT void put(u32 word)
{
	for (u32 m = 0x80000000u; m; m >>= 1) {
		reg_write(0x20E30080, 2);	/* low */
		delay((word & m) ? 3 * T : T);
		reg_write(0x20E30060, 2);	/* high */
		delay(T);
	}
	delay(4 * T);
}

/** Send a register and add it to the frame's check word x. */
#define PUT_REG(a)                      \
	do {                            \
		u32 v_ = reg_read(a);   \
		x ^= v_;                \
		put(v_);                \
	} while (0)

/** @brief Frame with clock, reset and power registers. */
BOOT_TEXT void report_system(u32 tag)
{
	u32 x = 0;

	put(0xC0DE0000u | tag);
	put(11);
	PUT_REG(CPR + 0);
	PUT_REG(CPR + 4);
	PUT_REG(CPR + 0x10);
	PUT_REG(CPR + 0x14);
	PUT_REG(CPR + 0x114);
	PUT_REG(PWR + 0x20);
	PUT_REG(PWR + 0x24);
	PUT_REG(PWR + 0x28);
	PUT_REG(PWR + 0x2c);
	PUT_REG(SCK + 0x48);
	PUT_REG(SCK + 0x50);
	put(x);
}

/** @brief Frame with SHAVE 0 control and core registers. */
BOOT_TEXT void report_shave(u32 tag)
{
	u32 x = 0;

	put(0xC0DE0000u | tag);
	put(19);
	PUT_REG(S0 + 0);
	PUT_REG(S0 + 0x20);
	PUT_REG(S0 + 0x24);
	PUT_REG(S0 + 0x1000);
	PUT_REG(S0 + 0x1004);
	PUT_REG(S0 + 0x100c);
	PUT_REG(S0 + 0x1010);
	PUT_REG(S0 + 0x1018);
	PUT_REG(S0 + 0x1020);
	PUT_REG(S0 + 0x1024);
	PUT_REG(S0 + 0x105c);
	PUT_REG(S0 + 0x1804);
	PUT_REG(S0 + 0x11c8);
	PUT_REG(S0 + 0x11cc);
	PUT_REG(S0 + 0x11f8);
	PUT_REG(S0 + 0x11a4);
	PUT_REG(S0 + 0x11a8);
	PUT_REG(S0 + 0x6010);
	PUT_REG(S0 + 0x7000);
	put(x);
}

BOOT_TEXT void dump_main(void)
{
	u32 i, r0, x;

	reg_write(0x20E30204, (reg_read(0x20E30204) & ~0x7fu) | 7);
	reg_write(0x20E30060, 2);
	delay(1u << 21);
	report_system(1);

	/* clocks the SHAVE group depends on */
	reg_write(CPR + 8, 0xA005004E);
	reg_write(CPR + 0xc, 0xC0);
	delay(64);
	/* power island on, SHAVE 0 clock off meanwhile */
	reg_write(SCK + 0x58, 1);
	delay(64);
	reg_write(CPR + 0x28, UPA);
	reg_write(CPR + 0x2c, 0);
	delay(64);
	reg_write(PWR + 0x28, reg_read(PWR + 0x28) | ISLAND);
	delay(400);
	reg_write(PWR + 0x24, reg_read(PWR + 0x24) | ISLAND);
	for (i = 0; i < 20000 && !(reg_read(PWR + 0x2c) & ISLAND); i++)
		;
	reg_write(CPR + 8, UPA);
	reg_write(CPR + 0xc, 0);
	delay(64);
	reg_write(CPR + 0x10, reg_read(CPR + 0x10) & ~UPA);
	reg_write(CPR + 0x10, reg_read(CPR + 0x10) | UPA);
	reg_write(CPR + 0x14, reg_read(CPR + 0x14));
	delay(64);
	reg_write(SCK + 0x54, 0xfffff000);
	delay(64);
	/* reset pulse */
	r0 = reg_read(SCK + 0x50);
	reg_write(SCK + 0x50, r0 & ~1u);
	delay(64);
	reg_write(SCK + 0x50, 0xffffffff);
	delay(64);
	reg_write(SCK + 0x54, 0xfffff001);	/* SHAVE 0 clock on */
	delay(64);
#ifdef RSTCLK
	/* second reset pulse, now with the clock running */
	reg_write(SCK + 0x50, r0 & ~1u);
	delay(64);
	reg_write(SCK + 0x50, 0xffffffff);
	delay(64);
#endif
#ifdef RSTALL
	/* the whole group */
	reg_write(SCK + 0x54, 0xffffffff);
	delay(64);
	reg_write(SCK + 0x50, 0);
	delay(64);
	reg_write(SCK + 0x50, 0xffffffff);
	delay(64);
#endif
	reg_write(PWR + 0x20, reg_read(PWR + 0x20) & ~ISLAND);	/* isolation off */
	delay(64);
	report_system(2);

	if (reg_read(PWR + 0x2c) & ISLAND) {
		/* halt and reset the core */
		reg_write(S0 + 0x1000, 0x804);
		for (i = 0; i < 20000 && (reg_read(S0 + 0x6010) & 1); i++)
			;
		reg_write(S0 + 0, 0xffffffea);
		reg_write(S0 + 0x1058, 0x2aa);
		reg_write(S0 + 0, 0xffffffd7);
		delay(64);
		/* caches bypassed, windows unused */
		reg_write(S0 + 0x24, 0);
		reg_write(S0 + 0x7000, 0);
		reg_write(S0 + 0x20, 0);
		reg_write(S0 + 0x6000, 0x20);
		delay(64);
		/* registers: stack, return address, argument; clear status */
		reg_write(S0 + 0x1000, 0x804);
		reg_write(S0 + 0x11cc, STACK - 16);
		reg_write(S0 + 0x11f8, HALT);
		reg_write(S0 + 0x11c8, ARG);
		reg_write(S0 + 0x1010, 0xffffffff);
		report_shave(3);

		/* the code as the chip sees it */
		x = 0;
		put(0xC0DE0004);
		put(8);
		PUT_REG(CODE);
		PUT_REG(CODE + 4);
		PUT_REG(CODE + 8);
		PUT_REG(CODE + 12);
		PUT_REG(CODE + 16);
		PUT_REG(CODE + 20);
		PUT_REG(HALT);
		PUT_REG(HALT + 4);
		put(x);

		/* start */
		reg_write(S0 + 0x1024, CODE);
		i = reg_read(S0 + 0x1000);
		reg_write(S0 + 0x1000, i & ~4u);
		delay(64);
		report_shave(5);
		report_shave(6);
		reg_write(S0 + 0x1000, 0x804);
		delay(64);
		report_shave(7);
#ifdef DATA
		/* 16 result words */
		x = 0;
		put(0xC0DE0008);
		put(16);
		for (i = 0; i < 16; i++)
			PUT_REG(DATA + 4 * i);
		put(x);
#endif
	}
	delay(1u << 22);
	reg_write(0x10F00020, 0);	/* chip reset */
	for (;;) {
	}
}

/**
 * @brief Busy loop of @p n iterations.
 *
 * A separate function on purpose: inlined, the compiler kept comparison
 * flags across the loop (the clobber was ignored).
 */
void delay(u32 n)
{
	__asm__ volatile("1: subcc %0,1,%0\n bne 1b\n nop\n" : "+r"(n) : : "memory");
}
