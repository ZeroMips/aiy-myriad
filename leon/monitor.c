// SPDX-License-Identifier: MIT
/**
 * @file monitor.c
 * @brief LEON monitor: lets the Raspberry Pi read and write chip memory over SPI.
 *
 * The monitor runs on the LEON control core of the Myriad 2. The boot ROM
 * leaves the SPI block ready as a slave (8 bit, mode 0, enabled), so the Pi
 * can talk to us right away. Chip GPIO 1 (wired to GPIO 13 on the Pi) is
 * the "ready" wire: low means a reply is waiting.
 *
 * A request consists of little-endian 32-bit words:
 *
 *     MAGIC op addr n check [data... xor]      check = op ^ addr ^ n ^ MAGIC
 *
 * Operations:
 * - 1: write n words to addr. Reply: ACK xor.
 * - 2: read n words from addr. Reply: ACK data... xor.
 * - 3: reset the chip.
 * - 4: run n commands of 3 words (kind, address, value), see run_commands().
 *      Reply: ACK failed read_values... xor.
 * - 5: DMA write: after the header the ready wire goes low (armed), the Pi
 *      sends n words, then the wire goes high (done). The result
 *      {ok, xor} is left at #RESULT for the Pi to read.
 * - 6: DMA read. Reply: ACK data... xor, the data is sent by DMA.
 * - 7: run a program from memory: n entries of 4 words at addr, see
 *      run_program(). Reply: ACK result result.
 */

typedef unsigned int u32;

/** Read a 32-bit hardware register. */
static inline u32 reg_read(u32 addr)
{
	return *(volatile u32 *)addr;
}

/** Write a 32-bit hardware register. */
static inline void reg_write(u32 addr, u32 val)
{
	*(volatile u32 *)addr = val;
}

/**
 * @brief Write 64 bits with a single store instruction.
 *
 * The start register of the internal (CMX) DMA only reacts to one 64-bit
 * store (std); two 32-bit stores do not start the channel.
 */
static inline void reg_write64(u32 addr, u32 lo, u32 hi)
{
	register u32 even __asm__("o2") = lo;
	register u32 odd __asm__("o3") = hi;

	__asm__ volatile("std %0,[%2]" : : "r"(even), "r"(odd), "r"(addr) : "memory");
}

/** Put a function in the section that the boot stream loads. */
#define BOOT_TEXT __attribute__((noinline, section(".text.start")))

/* DesignWare SSI (SPI) block, slave mode */
#define SPI		0x20E40000u
#define SPI_ENABLE	(SPI + 0x08)
#define SPI_STATUS	(SPI + 0x28)
#define SPI_DMA_CTRL	(SPI + 0x4c)	/* 1 = receive requests, 2 = send */
#define SPI_DMA_TX_LVL	(SPI + 0x50)
#define SPI_DMA_RX_LVL	(SPI + 0x54)
#define SPI_DATA	(SPI + 0x60)

/* SPI_STATUS bits */
#define SR_BUSY		0x1
#define SR_TX_NOT_FULL	0x2
#define SR_TX_EMPTY	0x4
#define SR_RX_NOT_EMPTY	0x8

/* GPIO block: chip GPIO 1 is the ready wire to the Pi */
#define GPIO_LOW	0x20E30080u	/* write 2: GPIO 1 low */
#define GPIO_HIGH	0x20E30060u	/* write 2: GPIO 1 high */
#define GPIO1_MODE	0x20E30204u	/* low 7 bits: pin function */

/* Synopsys DW_ahb_dmac: channel 0 = SPI receive, channel 1 = SPI send */
#define DMA		0x20200000u
#define DMA_CH_STRIDE	0x58
#define DMA_SAR		0x00	/* per channel: source address */
#define DMA_DAR		0x08	/* destination address */
#define DMA_LLP		0x10	/* linked list pointer, 0 = single block */
#define DMA_CTL_LO	0x18
#define DMA_CTL_HI	0x1c	/* block size in transfers */
#define DMA_CFG_LO	0x40
#define DMA_CFG_HI	0x44
#define DMA_RAW_TFR	(DMA + 0x2c0)
#define DMA_RAW_ERR	(DMA + 0x2e0)
#define DMA_CLEAR_TFR	(DMA + 0x338)
#define DMA_CLEAR_ERR	(DMA + 0x358)
#define DMA_CONFIG	(DMA + 0x398)
#define DMA_CH_ENABLE	(DMA + 0x3a0)	/* bit 8+n = write enable for bit n */

#define SPI_RX_HANDSHAKE 11
#define SPI_TX_HANDSHAKE 10

/* Internal (CMX) DMA, see run_program() */
#define CDMA_DONE	0x78802108u	/* bit 13+n: channel n finished */
#define CDMA_CLEAR	0x78802110u
#define CDMA_COUNT(ch)	(0x788020f0u + 8 * (ch))
#define CDMA_RESERVED	0x78802168u
#define CDMA_START(ch)	(0x78802120u + 8 * (ch))

/* SHAVE n registers at SHAVE_REGS + n * SHAVE_REG_STRIDE */
#define SHAVE_REGS		0x20F00000u
#define SHAVE_REG_STRIDE	0x10000
#define SHAVE_CTRL		0x1000	/* 0x804 halt, 0x800 run */
#define SHAVE_HALT_REASON	0x100c
#define SHAVE_CLEAR_STATUS	0x1010
#define SHAVE_PC		0x1024
#define SHAVE_I18		0x11c8	/* argument */
#define SHAVE_I19		0x11cc	/* stack pointer */
#define SHAVE_I30		0x11f8	/* return address */
#define SHAVE_STOPPED		0x3f000	/* halt reason after BRU.SWIH 0x1f */

#define CMX		0x70000000u	/* SHAVE n owns the slice at CMX + n * 128 KiB */
#define CMX_SLICE	0x20000

#define CPR_RESET	0x10F00020u	/* write 0: reset the whole chip */

#define CMD_BUF		0x701D0000u	/* commands of operation 4 */
#define CMD_BUF_MAX	4096u
#define RESULT		0x701DF000u	/* result of operation 5 */

/* Camera service, see cam_poll(); the host fills in the state (kit/camera.py) */
#define CIF		0x30FA0000u
#define CIF_FRAMES	(CIF + 0x20)	/* frame counter, goes up at a frame's last line */
#define CIF_LINE	(CIF + 0x28)	/* 0xFFFF0000 | the sensor's current line */
#define LCD		0x30FC0000u
#define LCD_STATE	(LCD + 0x18)	/* bits 12..15: 5 sending, 6 done; low bits count frames */
#define LCD_BUSY	0x1000u
#define CAM		0x701DE000u
#define CAM_ON		(CAM + 0x00)	/* 1: serve the camera */
#define CAM_LINES	(CAM + 0x04)	/* lines per frame, embedded data included */
#define CAM_SEEN	(CAM + 0x08)	/* CIF frame counter at the last re-arm */
#define CAM_WRITING	(CAM + 0x0c)	/* buffer the CIF writes now */
#define CAM_BUF(n)	(CAM + 0x10 + 4 * (n))	/* 0: frames for the host, 1, 2: the others */
#define CAM_GRAB	(CAM + 0x1c)	/* host: 1 = want a frame; 2 = being written, 3 = done */
#define CAM_FRAMES	(CAM + 0x20)	/* frames re-armed and passed on */
#define CAM_SIZE	(CAM + 0x24)	/* bytes the LCD sends per frame */
#define CAM_STRIDE	(CAM + 0x28)	/* bytes per line */
#define CAM_OUTPUT	(CAM + 0x2c)	/* 1: pass the frames on to the Pi */
#define CAM_MODE	(CAM + 0x30)	/* the sensor mode now (index into the mode blocks) */
#define CAM_MODES	(CAM + 0x34)	/* number of mode blocks, 0: don't follow mode switches */
#define CAM_SWITCHES	(CAM + 0x38)	/* mode switches followed */
#define CAM_ARM		(CAM + 0x3c)	/* 1: arm the CIF at the next blanking (after a switch) */
#define CAM_OUT_SWITCH	(CAM + 0x40)	/* 1: switch the LCD and transmitter at the next frame */
#define CAM_SKIPPED	(CAM + 0x44)	/* frames not passed on: the LCD was still sending */
/*
 * Mode block m: bytes per line (the receiver's word count), lines (embedded
 * data included), bytes the LCD sends, bytes per line in memory, buffers 1
 * and 2, number of CIF writes, number of output writes, then the writes
 * (address, value): CIF window and DMA size, then the whole output set-up
 * (D-PHY 2, transmitter, PLL, routing, LCD timing). An address with bit 0
 * set is a wait until any bit of the value is set (the PLL lock).
 */
#define CAM_MODE_BLOCK(m)	(CAM + 0x100 + 0x600 * (m))	/* two fit before RESULT */

/*
 * Profiling of run_program(): with PROF_MAGIC at PROF_ON, the loop count of
 * each entry's wait (DMA or SHAVEs) is stored at PROF_AT + 4 * entry.
 */
#define PROF_ON		(CAM + 0xE00)
#define PROF_AT		(CAM + 0xE04)
#define PROF_MAGIC	0x50524F46u	/* "PROF" */
#define MIPI_RX0_HEADER	0x30C00338u	/* last packet header of receiver 0: type << 24 | words << 8 */
#define CSI2_RAW10	0x2b

#define GRAB_WANTED	1
#define GRAB_WRITING	2
#define GRAB_DONE	3

#define MAGIC	0x4D594D31u	/* "1MYM" */
#define ACK	0x4F4B4159u
#define NAK	0x4E4F4E4Fu

BOOT_TEXT u32 apply_writes(u32 list, u32 n);
BOOT_TEXT void cif_arm(u32 buf);
BOOT_TEXT void cam_switch(u32 words);
BOOT_TEXT void cam_poll(void);
BOOT_TEXT u32 spi_recv(void);
BOOT_TEXT void spi_send(u32 word);
BOOT_TEXT void monitor_main(void);

/* Entry point: own stack below 0x701E6000, then into C. */
__asm__(".section .text.start,\"ax\"\n"
	".globl cmain\n"
	"cmain:\n"
	" sethi 0x1c0798, %sp\n"
	" ba monitor_main\n"
	" nop\n");

/**
 * @brief Apply @p n register writes (address, value) from @p list; an
 * address with bit 0 set waits (at most 10^6 reads, about 0.1 s) until the
 * register has any bit of the value set.
 *
 * @return the end of the list
 */
u32 apply_writes(u32 list, u32 n)
{
	for (; n; n--, list += 8) {
		u32 addr = reg_read(list), val = reg_read(list + 4);

		if (addr & 1) {
			for (u32 left = 1000000; left && !(reg_read(addr & ~1u) & val); left--) {
			}
		} else {
			reg_write(addr, val);
		}
	}
	return list;
}

/** @brief Re-arm the CIF's DMA for one frame into @p buf (Google's 0x80400968). */
void cif_arm(u32 buf)
{
	reg_write(CIF + 0xe0, 0x600);
	reg_write(CIF + 0xdc, 1);
	reg_write(CIF + 0xe4, buf);
	reg_write(CIF + 0xf0, buf);
	reg_write(CIF + 0x0c, 0xfffff);
	reg_write(CIF + 0xe0, 0x601);
}

/**
 * @brief Follow a sensor mode switch: the Pi changed the sensor's mode (a
 * full-size photo, and back), which shows as another line length in the
 * receiver's packet headers. Applies the mode block with that line length:
 * its CIF writes (window and DMA size), sizes and buffers. The LCD may still
 * be sending the last frame of the old mode, so its timing and the
 * transmitter's frame format are switched only before the first frame of
 * the new mode is sent (#CAM_OUT_SWITCH). The CIF is armed only at the next
 * blanking of the new mode (#CAM_ARM, see cam_poll()): armed in the middle
 * of a frame, the first frame would start with whatever line comes next,
 * and the Pi takes the first frame it gets for its photo. A frame the host
 * asked for that was being written is asked for again; new ones wait for
 * mode 0.
 *
 * @param words bytes per line in the last header
 */
void cam_switch(u32 words)
{
	u32 modes = reg_read(CAM_MODES), m, block;

	for (m = 0; m < modes; m++)
		if (reg_read(CAM_MODE_BLOCK(m)) == words)
			break;
	if (m == modes)
		return;		/* unknown mode: leave everything as it is */
	block = CAM_MODE_BLOCK(m);
	reg_write(CIF + 0xe0, 0x600);
	apply_writes(block + 32, reg_read(block + 24));
	reg_write(CAM_LINES, reg_read(block + 4));
	reg_write(CAM_SIZE, reg_read(block + 8));
	reg_write(CAM_STRIDE, reg_read(block + 12));
	reg_write(CAM_BUF(1), reg_read(block + 16));
	reg_write(CAM_BUF(2), reg_read(block + 20));
	reg_write(CAM_WRITING, reg_read(block + 16));
	if (reg_read(CAM_GRAB) == GRAB_WRITING)
		reg_write(CAM_GRAB, GRAB_WANTED);
	reg_write(CAM_MODE, m);
	reg_write(CAM_SWITCHES, reg_read(CAM_SWITCHES) + 1);
	reg_write(CAM_ARM, 1);
	reg_write(CAM_OUT_SWITCH, 1);
}

/**
 * @brief Serve the camera: re-arm the CIF after each frame and pass the
 * frame on to the Pi.
 *
 * The CIF's DMA and the LCD controller stop after each frame; Google's
 * firmware restarts them in the CIF's frame interrupt. We have no interrupt
 * handler, so the monitor calls this from every loop it waits in; it costs
 * one memory read while the service is off and two register reads while no
 * frame has ended.
 *
 * Re-armed only in the vertical blanking (the line register then stays at
 * the last line for about 8 ms): re-armed in the middle of a frame, the DMA
 * would start with whatever line comes next. A missed blanking costs one
 * frame; the DMA has stopped, so the buffer still holds a whole frame.
 *
 * The CIF alternates between buffers 1 and 2. When the host asks for a
 * frame (#CAM_GRAB = 1), the next frame goes into buffer 0 instead, which
 * nothing else writes: the network reads it from there while the camera
 * goes on in buffers 1 and 2. Only in mode 0: buffer 0 has its size.
 *
 * The LCD is started only when it is idle; a frame that ends while it is
 * still sending is not passed on (#CAM_SKIPPED).
 *
 * Sensor mode switches are followed with cam_switch().
 */
void cam_poll(void)
{
	u32 frame, done, next, grab, size, stride, header;

	if (!reg_read(CAM_ON))
		return;
	header = reg_read(MIPI_RX0_HEADER);
	if (reg_read(CAM_MODES) && header >> 24 == CSI2_RAW10 &&
	    ((header >> 8) & 0xffff) != reg_read(CAM_MODE_BLOCK(reg_read(CAM_MODE))))
		cam_switch((header >> 8) & 0xffff);
	frame = reg_read(CIF_FRAMES);
	if (reg_read(CAM_ARM)) {
		/* first frame after a switch: start at the blanking */
		if (reg_read(CIF_LINE) == (0xffff0000u | reg_read(CAM_LINES))) {
			cif_arm(reg_read(CAM_WRITING));
			reg_write(CAM_SEEN, frame);
			reg_write(CAM_ARM, 0);
		}
		return;
	}
	if (frame == reg_read(CAM_SEEN) ||
	    reg_read(CIF_LINE) != (0xffff0000u | reg_read(CAM_LINES)))
		return;

	done = reg_read(CAM_WRITING);
	grab = reg_read(CAM_GRAB);
	if (grab == GRAB_WRITING && done == reg_read(CAM_BUF(0)))
		grab = GRAB_DONE;
	if (grab == GRAB_WANTED && !reg_read(CAM_MODE)) {
		next = reg_read(CAM_BUF(0));
		grab = GRAB_WRITING;
	} else {
		next = done == reg_read(CAM_BUF(1)) ? reg_read(CAM_BUF(2)) : reg_read(CAM_BUF(1));
	}

	cif_arm(next);

	if (reg_read(CAM_OUTPUT) && reg_read(LCD_STATE) & LCD_BUSY) {
		/*
		 * The LCD is still sending the previous frame (a full-size frame
		 * takes about 110 ms): restarting it now would cut that frame
		 * short, and the Pi would get the pieces of two frames as one.
		 */
		reg_write(CAM_SKIPPED, reg_read(CAM_SKIPPED) + 1);
	} else if (reg_read(CAM_OUTPUT)) {
		if (reg_read(CAM_OUT_SWITCH)) {
			/* first frame of a new mode: the LCD is idle, switch it and the transmitter */
			u32 block = CAM_MODE_BLOCK(reg_read(CAM_MODE));

			apply_writes(block + 32 + 8 * reg_read(block + 24), reg_read(block + 28));
			reg_write(CAM_OUT_SWITCH, 0);
		}
		/* LCD layer off, on with the finished frame, start (0x80403ef8, 0x80403ea4) */
		size = reg_read(CAM_SIZE);
		stride = reg_read(CAM_STRIDE);
		reg_write(LCD + 0x45c, 0);
		reg_write(LCD + 0x08, 8);
		reg_write(LCD + 0x460, done);
		reg_write(LCD + 0x464, done);
		reg_write(LCD + 0x468, size);
		reg_write(LCD + 0x46c, size);
		reg_write(LCD + 0x474, stride);
		reg_write(LCD + 0x478, stride);
		reg_write(LCD + 0x45c, 0x601);
		reg_write(LCD + 0x30, 0);
		reg_write(LCD + 0x34, 0);
		reg_write(LCD + 0x2000, 0x40004);
		reg_write(LCD, 0x8ec46);
		reg_write(LCD + 0x2044, 1);
	}

	reg_write(CAM_SEEN, frame);
	reg_write(CAM_WRITING, next);
	reg_write(CAM_GRAB, grab);
	reg_write(CAM_FRAMES, reg_read(CAM_FRAMES) + 1);
}

/** @brief Receive one little-endian 32-bit word from the Pi. */
BOOT_TEXT u32 spi_recv(void)
{
	u32 word = 0;

	for (int shift = 0; shift < 32; shift += 8) {
		while (!(reg_read(SPI_STATUS) & SR_RX_NOT_EMPTY))
			cam_poll();
		word |= (reg_read(SPI_DATA) & 0xff) << shift;
	}
	return word;
}

/**
 * @brief Send one 32-bit word to the Pi, low byte first.
 *
 * While the send FIFO is full the ready wire is pulled low, so the Pi
 * starts clocking; the bytes it clocks in while we send are dropped.
 */
BOOT_TEXT void spi_send(u32 word)
{
	for (int i = 0; i < 4; i++) {
		u32 status;

		while (!((status = reg_read(SPI_STATUS)) & SR_TX_NOT_FULL)) {
			reg_write(GPIO_LOW, 2);
			if (status & SR_RX_NOT_EMPTY)
				reg_read(SPI_DATA);
			cam_poll();
		}
		reg_write(SPI_DATA, word & 0xff);
		word >>= 8;
		if (status & SR_RX_NOT_EMPTY)
			reg_read(SPI_DATA);
	}
}

BOOT_TEXT u32 spi_dma(u32 send, u32 addr, u32 len, u32 first);

/**
 * @brief Move data between SPI and memory with the AHB DMA.
 *
 * @param send  1: memory to SPI (channel 1), 0: SPI to memory (channel 0)
 * @param addr  memory address
 * @param len   number of bytes, moved in blocks of at most 4092
 * @param first 1: pull the ready wire low once the first block is armed
 * @return 1 when everything was moved, 0 on a DMA error or timeout
 */
u32 spi_dma(u32 send, u32 addr, u32 len, u32 first)
{
	u32 ch = DMA + (send ? DMA_CH_STRIDE : 0), bit = 1u << send;

	while (len) {
		u32 block = len > 4092 ? 4092 : len, timeout = 3000000;

		reg_write(DMA_CLEAR_TFR, bit);
		reg_write(DMA_CLEAR_ERR, bit);
		if (send) {
			reg_write(ch + DMA_SAR, addr);
			reg_write(ch + DMA_DAR, SPI_DATA);
			/*
			 * interrupt on, fixed destination, bursts 8 out / 4 in,
			 * memory to peripheral
			 */
			reg_write(ch + DMA_CTL_LO, 1 | 2 << 7 | 2 << 11 | 1 << 14 | 1 << 20);
			reg_write(ch + DMA_CFG_HI, SPI_TX_HANDSHAKE << 11);
		} else {
			reg_write(ch + DMA_SAR, SPI_DATA);
			reg_write(ch + DMA_DAR, addr);
			/* interrupt on, fixed source, bursts of 8, peripheral to memory */
			reg_write(ch + DMA_CTL_LO, 1 | 2 << 9 | 2 << 11 | 2 << 14 | 2 << 20);
			reg_write(ch + DMA_CFG_HI, SPI_RX_HANDSHAKE << 7);
		}
		reg_write(ch + DMA_LLP, 0);
		reg_write(ch + DMA_CTL_HI, block);
		reg_write(ch + DMA_CFG_LO, 5 << 5);	/* priority 5 */
		reg_write(DMA_CH_ENABLE, bit << 8 | bit);
		/*
		 * Switch the SPI request line on only now: an old request
		 * would fetch a byte from the empty FIFO.
		 */
		reg_write(SPI_DMA_CTRL, send ? 2 : 1);
		if (first) {
			reg_write(GPIO_LOW, 2);
			first = 0;
		}
		while (!(reg_read(DMA_RAW_TFR) & bit)) {
			if (!timeout-- || (reg_read(DMA_RAW_ERR) & bit)) {
				reg_write(DMA_CH_ENABLE, bit << 8);
				reg_write(SPI_DMA_CTRL, 0);
				return 0;
			}
			cam_poll();
		}
		addr += block;
		len -= block;
	}
	reg_write(SPI_DMA_CTRL, 0);
	return 1;
}

BOOT_TEXT u32 xor_words(u32 addr, u32 count);

/** @brief XOR of @p count words starting at @p addr (the transfer check). */
u32 xor_words(u32 addr, u32 count)
{
	u32 x = 0;

	while (count--) {
		x ^= reg_read(addr);
		addr += 4;
	}
	return x;
}

BOOT_TEXT u32 decode_heads(u32 params);

/**
 * @brief Order key of a 16-bit float: keys compare as unsigned integers in
 * the order of the values (-0 counts as +0). NaN is not expected.
 */
static inline u32 half_key(u32 h)
{
	if (h == 0x8000)
		h = 0;
	return h & 0x8000 ? 0x7fff - (h & 0x7fff) : h | 0x8000;
}

/** @brief 16-bit float number @p i at @p addr (little-endian halves of 32-bit words). */
static inline u32 half_at(u32 addr, u32 i)
{
	u32 word = reg_read(addr + 4 * (i >> 1));

	return i & 1 ? word >> 16 : word & 0xffff;
}

/**
 * @brief Candidate boxes from the YOLOX detection heads (program entry 4).
 *
 * Only comparisons: for each cell whose object logit reaches the threshold,
 * the class with the largest logit (the first one of equal logits), and if
 * that reaches the threshold too, one row for the host. The host computes
 * the scores and boxes from the rows (kit/yolo_post.py decoded()). A score
 * sigmoid(obj) * sigmoid(class) can only reach t if both logits reach
 * logit(t), so with a threshold a little below logit(t) the rows hold every
 * box the host would find from the whole heads.
 *
 * Parameter block (words): threshold (half_key() of a 16-bit float), number
 * of heads, output address, most rows; then per head: box tensor (channels
 * x y w h obj, one plane of 8), class tensor (80 channels in 10 planes),
 * cells. Tensors are [plane][cell][8] 16-bit floats.
 *
 * Output: number of rows, then rows of 4 words: head << 28 | class << 16 |
 * cell, obj | class logit << 16, x | y << 16, w | h << 16.
 *
 * @param params address of the parameter block
 * @return 0, or 1 if there were more rows than room (the rest is dropped)
 */
u32 decode_heads(u32 params)
{
	u32 threshold = reg_read(params), heads = reg_read(params + 4);
	u32 out = reg_read(params + 8), most = reg_read(params + 12);
	u32 rows = 0, full = 0;

	for (u32 h = 0; h < heads; h++) {
		u32 head = params + 16 + 12 * h;
		u32 box = reg_read(head), cls = reg_read(head + 4), cells = reg_read(head + 8);

		for (u32 i = 0; i < cells; i++) {
			u32 cell = box + 16 * i, obj = half_at(cell, 4), best = 0, best_key = 0;

			if (half_key(obj) < threshold)
				continue;
			for (u32 c = 0; c < 80; c++) {
				u32 key = half_key(half_at(cls + ((c >> 3) * cells + i) * 16, c & 7));

				if (key > best_key) {
					best_key = key;
					best = c;
				}
			}
			if (best_key < threshold)
				continue;
			if (rows == most) {
				full = 1;
				continue;
			}
			u32 row = out + 4 + 16 * rows++;
			u32 logit = half_at(cls + ((best >> 3) * cells + i) * 16, best & 7);

			reg_write(row, h << 28 | best << 16 | i);
			reg_write(row + 4, obj | logit << 16);
			reg_write(row + 8, reg_read(cell));
			reg_write(row + 12, reg_read(cell + 4));
		}
		cam_poll();
	}
	reg_write(out, rows);
	return full;
}

BOOT_TEXT u32 run_program(u32 prog, u32 count);

/**
 * @brief Run a program of DMA and SHAVE steps from memory (operation 7).
 *
 * Each entry has 4 words: kind, a, b, c.
 * - 0: start internal DMA channel a with the order chain at b, c orders.
 * - 1: wait until all DMA channels in mask a (bits 13+n) are done.
 * - 2: start the SHAVEs in mask a at offset b of their slice; c is the
 *      job list, 64 bytes per SHAVE, passed in i18.
 * - 3: wait for the SHAVEs in mask a, c is the job list: each job must
 *      carry its done mark (word 15 = 1) and the SHAVE must be stopped.
 *      Right after a start the halt register still shows the previous
 *      stop, hence the done mark.
 * - 4: candidate boxes from the detection heads, parameter block at a
 *      (decode_heads()); fails if there was not room for all rows.
 *
 * With profiling on (#PROF_ON), the number of wait loops of each entry is
 * stored for the Pi (0 for entries that do not wait).
 *
 * @param prog  address of the first entry
 * @param count number of entries
 * @return 0 when all entries ran, otherwise index+1 of the failed entry
 */
u32 run_program(u32 prog, u32 count)
{
	u32 prof = reg_read(PROF_ON) == PROF_MAGIC ? reg_read(PROF_AT) : 0;

	for (u32 i = 0; i < count; i++, prog += 16) {
		u32 kind = reg_read(prog), a = reg_read(prog + 4);
		u32 b = reg_read(prog + 8), c = reg_read(prog + 12);
		u32 timeout = 20000000;

		if (kind == 0) {
			reg_write(CDMA_CLEAR, 0x2000u << a);
			reg_write(CDMA_COUNT(a), c - 1);
			reg_write(CDMA_RESERVED, 0);
			reg_write64(CDMA_START(a), b, 1);
		} else if (kind == 1) {
			while ((reg_read(CDMA_DONE) & a) != a) {
				if (!timeout--)
					return i + 1;
				cam_poll();
			}
		} else if (kind == 2) {
			u32 mask = a, regs = SHAVE_REGS, slice = CMX, job = c;

			for (; mask; mask >>= 1, regs += SHAVE_REG_STRIDE,
			     slice += CMX_SLICE, job += 64) {
				if (!(mask & 1))
					continue;
				reg_write(job + 60, 0);
				reg_write(regs + SHAVE_CTRL, 0x804);
				reg_write(regs + SHAVE_I19, slice + 0x1FFF0);
				reg_write(regs + SHAVE_I30, slice);	/* stop stub at +0 */
				reg_write(regs + SHAVE_I18, job);
				reg_write(regs + SHAVE_CLEAR_STATUS, 0xffffffff);
				reg_write(regs + SHAVE_PC, slice + b);
				reg_write(regs + SHAVE_CTRL, 0x800);
			}
		} else if (kind == 3) {
			u32 mask = a, regs = SHAVE_REGS, job = c;

			for (; mask; mask >>= 1, regs += SHAVE_REG_STRIDE, job += 64) {
				if (!(mask & 1))
					continue;
				while (reg_read(job + 60) != 1 ||
				       (reg_read(regs + SHAVE_HALT_REASON) & SHAVE_STOPPED) !=
					       SHAVE_STOPPED) {
					if (!timeout--)
						return i + 1;
					cam_poll();
				}
			}
		} else if (kind == 4) {
			if (decode_heads(a))
				return i + 1;
		} else {
			return i + 1;
		}
		if (prof)
			reg_write(prof + 4 * i, 20000000 - timeout);
	}
	return 0;
}

/**
 * @brief Run the commands of operation 4 from #CMD_BUF.
 *
 * Commands of 3 words (kind, address, value):
 * - 0: write value.
 * - 1: wait until the register equals value, at most @p limit loops.
 * - 2: read; the value is stored for the reply.
 * - 3: 64-bit write of (value, 1), see reg_write64().
 * - 4: wait until the register has any bit of value set, at most @p limit
 *      loops.
 *
 * After a failed wait, writes are skipped and reads give 0. The values
 * read are stored from #CMD_BUF on, over commands already done.
 *
 * @param count  number of commands
 * @param limit  loop limit for waits (the address word of the request)
 * @param nread  out: number of values read
 * @return 0, or the byte offset + 1 of the failed wait command
 */
static inline __attribute__((always_inline))
u32 run_commands(u32 count, u32 limit, u32 *nread)
{
	u32 *cmd = (u32 *)CMD_BUF, *end = cmd + 3 * count, *out = (u32 *)CMD_BUF;
	u32 n = 0, failed = 0;

	for (; cmd != end; cmd += 3) {
		u32 kind = reg_read((u32)cmd), addr = reg_read((u32)cmd + 4);
		u32 val = reg_read((u32)cmd + 8);

		if (kind == 0) {
			if (!failed)
				reg_write(addr, val);
		} else if (kind == 1 || kind == 4) {
			if (!failed) {
				u32 left = limit;

				while (kind == 1 ? reg_read(addr) != val : !(reg_read(addr) & val)) {
					if (!left--) {
						failed = ((u32)cmd - CMD_BUF) + 1;
						break;
					}
					cam_poll();
				}
			}
		} else if (kind == 3) {
			if (!failed)
				reg_write64(addr, val, 1);
		} else {
			reg_write((u32)(out + n), failed ? 0 : reg_read(addr));
			n++;
		}
	}
	*nread = n;
	return failed;
}

/** @brief Set up SPI and the ready wire, then serve requests forever. */
BOOT_TEXT void monitor_main(void)
{
	reg_write(SPI_ENABLE, 0);
	reg_write(SPI_DMA_TX_LVL, 16);
	reg_write(SPI_DMA_RX_LVL, 7);
	reg_write(SPI_DMA_CTRL, 0);
	reg_write(SPI_ENABLE, 1);
	reg_write(DMA_CONFIG, 1);
	reg_write(GPIO1_MODE, (reg_read(GPIO1_MODE) & ~0x7fu) | 7);
	reg_write(GPIO_HIGH, 2);
	reg_write(CAM_ON, 0);

	for (;;) {
		u32 word = 0, op, addr, n, x;

		/* hunt for the magic word, byte by byte */
		while (word != MAGIC) {
			while (!(reg_read(SPI_STATUS) & SR_RX_NOT_EMPTY))
				cam_poll();
			word = (word >> 8) | (reg_read(SPI_DATA) << 24);
		}
		op = spi_recv();
		addr = spi_recv();
		n = spi_recv();
		x = spi_recv();

		if ((op ^ addr ^ n ^ MAGIC) != x || (addr & 3 && op != 4)) {
			spi_send(NAK);
			spi_send(x);
		} else if (op == 1) {
			x = 0;
			while (n--) {
				word = spi_recv();
				x ^= word;
				reg_write(addr, word);
				addr += 4;
			}
			if (spi_recv() == x)
				spi_send(ACK);
			else
				spi_send(NAK);
			spi_send(x);
		} else if (op == 2) {
			spi_send(ACK);
			x = 0;
			while (n--) {
				word = reg_read(addr);
				x ^= word;
				spi_send(word);
				addr += 4;
			}
			spi_send(x);
		} else if (op == 4 && n <= CMD_BUF_MAX) {
			u32 *p, *end = (u32 *)CMD_BUF + 3 * n, failed, nread;

			x = 0;
			for (p = (u32 *)CMD_BUF; p != end; p++) {
				word = spi_recv();
				x ^= word;
				*(volatile u32 *)p = word;
			}
			if (spi_recv() != x) {
				spi_send(NAK);
				spi_send(x);
			} else {
				failed = run_commands(n, addr, &nread);
				x = failed;
				spi_send(ACK);
				spi_send(failed);
				for (u32 i = 0; i < nread; i++) {
					word = reg_read(CMD_BUF + 4 * i);
					x ^= word;
					spi_send(word);
				}
				spi_send(x);
			}
		} else if (op == 5) {
			u32 ok = spi_dma(0, addr, n * 4, 1);

			reg_write(RESULT + 4, xor_words(addr, n));
			reg_write(RESULT, ok);
			while (reg_read(SPI_STATUS) & SR_RX_NOT_EMPTY)
				reg_read(SPI_DATA);
			reg_write(GPIO_HIGH, 2);
			continue;
		} else if (op == 6) {
			x = xor_words(addr, n);
			spi_send(ACK);
			if (!spi_dma(1, addr, n * 4, 1))
				x = ~x;
			spi_send(x);
		} else if (op == 7) {
			x = run_program(addr, n);
			spi_send(ACK);
			spi_send(x);
			spi_send(x);
		} else if (op == 3) {
			reg_write(CPR_RESET, 0);
			for (;;) {
			}
		} else {
			spi_send(NAK);
			spi_send(x);
		}
		/* short replies fit the FIFO: announce them here */
		reg_write(GPIO_LOW, 2);
		/* wait until the Pi has fetched everything */
		while (!(reg_read(SPI_STATUS) & SR_TX_EMPTY)) {
			if (reg_read(SPI_STATUS) & SR_RX_NOT_EMPTY)
				reg_read(SPI_DATA);
			cam_poll();
		}
		while (reg_read(SPI_STATUS) & SR_BUSY) {
		}
		while (reg_read(SPI_STATUS) & SR_RX_NOT_EMPTY)
			reg_read(SPI_DATA);
		reg_write(GPIO_HIGH, 2);
	}
}
