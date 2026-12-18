// SPDX-License-Identifier: MIT
/**
 * @file spidump.c
 * @brief Reads the SPI slave block as the boot ROM leaves it.
 *
 * Nothing is written to the SPI block. The values go out twice as a frame
 * on the pulse wire (see dump1.c), then the chip resets itself.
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

#define SPI 0x20E40000u

BOOT_TEXT void delay(u32 n);
BOOT_TEXT void put(u32 word);
BOOT_TEXT void spidump_main(void);

/* Entry point: own stack below 0x701E6000, then into C. */
__asm__(".section .text.start,\"ax\"\n"
	".globl cmain\n"
	"cmain:\n"
	" sethi 0x1c0798, %sp\n"
	" ba spidump_main\n"
	" nop\n");

/** @brief Send one word on the pulse wire, see dump1.c. */
BOOT_TEXT void put(u32 word)
{
	for (u32 m = 0x80000000u; m; m >>= 1) {
		reg_write(0x20E30080, 2);
		delay((word & m) ? 3 * T : T);
		reg_write(0x20E30060, 2);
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

BOOT_TEXT void spidump_main(void)
{
	u32 x = 0;
	/* read these before anything else */
	u32 rx = reg_read(SPI + 0x24), sr = reg_read(SPI + 0x28);

	reg_write(0x20E30204, (reg_read(0x20E30204) & ~0x7fu) | 7);
	reg_write(0x20E30060, 2);
	delay(1u << 21);
	for (int k = 0; k < 2; k++) {
		x = 0;
		put(0xC0DE0009);
		put(21);
		x ^= rx;
		put(rx);
		x ^= sr;
		put(sr);
		PUT_REG(SPI + 0x00);
		PUT_REG(SPI + 0x04);
		PUT_REG(SPI + 0x08);
		PUT_REG(SPI + 0x18);
		PUT_REG(SPI + 0x1c);
		PUT_REG(SPI + 0x20);
		PUT_REG(SPI + 0x24);
		PUT_REG(SPI + 0x28);
		PUT_REG(SPI + 0x2c);
		PUT_REG(SPI + 0x34);
		PUT_REG(SPI + 0x4c);
		PUT_REG(SPI + 0x58);
		PUT_REG(SPI + 0x5c);
		PUT_REG(0x20E30240);
		PUT_REG(0x20E30244);
		PUT_REG(0x20E30248);
		PUT_REG(0x20E3024c);
		PUT_REG(0x10F00114);
		PUT_REG(0x10F00004);
		put(x);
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
