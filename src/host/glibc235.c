/* SPDX-License-Identifier: GPL-2.0-or-later
 * mpo-host on servers older than the machine that links it (Ubuntu 22.04: glibc 2.35, Debian 12: 2.36). Compiled on
 * Ubuntu 24.04, the number and scan functions go to glibc 2.38's __isoc23_ names, and the static libstdc++ asks for
 * glibc 2.36's arc4random: both are given here, inside the program (hidden: never a stand-in for the system's own). The
 * C23 names differ by the "0b" prefix only, which nothing here reads.
 * No system header: they would send these very calls back to the __isoc23_ names, and each would call itself for ever
 * (the engine's linux_baseline_shims.c is for a build against old headers, where that does not happen). */
typedef __builtin_va_list va_list;
typedef struct _IO_FILE FILE;
extern FILE *stdin;
extern int *__errno_location(void);
extern void abort(void) __attribute__((noreturn));
extern long getrandom(void *buf, unsigned long n, unsigned flags);
#define OLD(ret, name, ...) extern ret old_##name(__VA_ARGS__) __asm__(#name)
#define SHIM __attribute__((visibility("hidden")))

OLD(long, strtol, const char *, char **, int);
OLD(unsigned long, strtoul, const char *, char **, int);
OLD(long long, strtoll, const char *, char **, int);
OLD(unsigned long long, strtoull, const char *, char **, int);
OLD(int, vsscanf, const char *, const char *, va_list);
OLD(int, vfscanf, FILE *, const char *, va_list);

SHIM long __isoc23_strtol(const char *s, char **e, int b) { return old_strtol(s, e, b); }
SHIM unsigned long __isoc23_strtoul(const char *s, char **e, int b) { return old_strtoul(s, e, b); }
SHIM long long __isoc23_strtoll(const char *s, char **e, int b) { return old_strtoll(s, e, b); }
SHIM unsigned long long __isoc23_strtoull(const char *s, char **e, int b) { return old_strtoull(s, e, b); }

#define SCAN(call) do { va_list ap; __builtin_va_start(ap, f); int r = call; __builtin_va_end(ap); return r; } while (0)
SHIM int __isoc23_sscanf(const char *s, const char *f, ...) { SCAN(old_vsscanf(s, f, ap)); }
SHIM int __isoc23_fscanf(FILE *h, const char *f, ...) { SCAN(old_vfscanf(h, f, ap)); }
SHIM int __isoc23_scanf(const char *f, ...) { SCAN(old_vfscanf(stdin, f, ap)); }
SHIM int __isoc23_vsscanf(const char *s, const char *f, va_list ap) { return old_vsscanf(s, f, ap); }
SHIM int __isoc23_vfscanf(FILE *h, const char *f, va_list ap) { return old_vfscanf(h, f, ap); }

SHIM unsigned arc4random(void)
{
	unsigned v;
	for (;;) {
		long n = getrandom(&v, sizeof v, 0);
		if (n == (long)sizeof v)
			return v;
		if (n < 0 && *__errno_location() != 4 /* EINTR */)
			abort();
	}
}
