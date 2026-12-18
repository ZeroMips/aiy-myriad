// SPDX-License-Identifier: MIT
/**
 * @file host.c
 * @brief Windows loader for Intel's SHAVE compiler, assembler and linker.
 *
 * The Lenovo driver package contains the tools only as DLLs
 * (moviCompile64.dll, moviAsm64.dll, moviLLD64.dll), meant to be called
 * from a driver at run time. This small program loads one of them under
 * Wine and calls its entry point with a file in memory.
 *
 * Usage (see shave/movi.sh and host/shv.py):
 *   host.exe cc INPUT x ARGS...   compile C to assembly (entry "main")
 *   host.exe as INPUT x ARGS...   assemble (entry "process")
 *   host.exe ld OBJECT x ARGS...  link; the linker script is named by $LDS
 * The "x" is replaced by the tool's own name (its argv[0]). The output goes
 * to the file named by $OUTF; messages go to stdout.
 *
 * Build: python3 -m ziglang cc -target x86_64-windows-gnu -O1 -w \
 *        -o shave/mvc/bin/host.exe shave/host.c
 */
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Entry points, as far as they could be worked out from the DLLs. */
typedef int (*cc_fn)(int argc, char **argv, void *in, size_t in_len, void **out,
		     size_t *out_len, void **diag, size_t *diag_len);
typedef int (*as_fn)(int argc, char **argv, void *in, unsigned int in_len, void **out,
		     size_t *out_len, void **diag, size_t *diag_len);

/** A file in memory. */
struct buf {
	void *p;
	size_t n;
};

/** A list of files. */
struct buf_list {
	struct buf *items;
	size_t n;
};

/** @brief Read a whole file into memory (16 zero bytes appended); NULL on error. */
static void *read_file(const char *name, size_t *len)
{
	FILE *f = fopen(name, "rb");
	void *p;

	if (!f)
		return NULL;
	fseek(f, 0, SEEK_END);
	*len = ftell(f);
	rewind(f);
	p = calloc(1, *len + 16);
	fread(p, 1, *len, f);
	fclose(f);
	return p;
}

/** @brief Write @p n bytes to the file named by $OUTF, if both exist. */
static void write_output(const void *p, size_t n)
{
	const char *name = getenv("OUTF");
	FILE *f;

	if (!p || !n || !name)
		return;
	f = fopen(name, "wb");
	fwrite(p, 1, n, f);
	fclose(f);
}

/**
 * @brief Link: object file and linker script go in as a list of two files.
 *
 * The list structures get spare room behind them, because their real size
 * inside the linker is unknown.
 */
static int run_linker(int argc, char **argv)
{
	static struct buf in[2];
	struct {
		struct buf_list v, spare[7];
	} input = { 0 };
	struct {
		struct buf v, spare[7];
	} output = { 0 };
	const char *names[2] = { argv[2], getenv("LDS") };
	int (*process)(int, char **, struct buf_list *, struct buf *);
	HMODULE dll;
	int r;

	for (int k = 0; k < 2; k++) {
		in[k].p = names[k] ? read_file(names[k], &in[k].n) : NULL;
		if (!in[k].p) {
			puts("no input");
			return 3;
		}
	}
	dll = LoadLibraryA("moviLLD64.dll");
	if (!dll) {
		printf("load error %lu\n", GetLastError());
		return 4;
	}
	process = (void *)GetProcAddress(dll, "process");
	if (!process) {
		puts("no export");
		return 5;
	}
	input.v.items = in;
	input.v.n = 2;
	argv[3] = "moviLLD.dll";
	r = process(argc - 3, argv + 3, &input.v, &output.v);
	fflush(stdout);
	printf("ret %d out %llu\n", r, (unsigned long long)output.v.n);
	if (!r)
		write_output(output.v.p, output.v.n);
	fflush(stdout);
	ExitProcess(r ? 1 : 0);
}

int main(int argc, char **argv)
{
	void *in, *out = 0, *diag = 0;
	size_t in_len, out_len = 0, diag_len = 0;
	int is_cc, r;
	HMODULE dll;
	FARPROC entry;

	if (argc < 5)
		return 2;
	if (!strcmp(argv[1], "ld"))
		return run_linker(argc, argv);

	is_cc = !strcmp(argv[1], "cc");
	in = read_file(argv[2], &in_len);
	if (!in) {
		puts("no input");
		return 3;
	}
	dll = LoadLibraryA(is_cc ? "moviCompile64.dll" : "moviAsm64.dll");
	if (!dll) {
		printf("load error %lu\n", GetLastError());
		return 4;
	}
	entry = GetProcAddress(dll, is_cc ? "main" : "process");
	if (!entry) {
		puts("no export");
		return 5;
	}
	argv[3] = is_cc ? "moviCompile.dll" : "moviAsm.dll";
	if (is_cc)
		r = ((cc_fn)entry)(argc - 3, argv + 3, in, in_len, &out, &out_len,
				   &diag, &diag_len);
	else
		r = ((as_fn)entry)(argc - 3, argv + 3, in, (unsigned int)in_len, &out,
				   &out_len, &diag, &diag_len);
	printf("ret %d out %llu diag %llu\n", r, (unsigned long long)out_len,
	       (unsigned long long)diag_len);
	if (diag && diag_len)
		fwrite(diag, 1, diag_len < 8000 ? diag_len : 8000, stdout);
	write_output(out, out_len);
	fflush(stdout);
	ExitProcess(r ? 1 : 0);
}
