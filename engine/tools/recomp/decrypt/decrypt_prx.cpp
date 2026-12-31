// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
// Decrypts a ~SCE/~PSP wrapped PRX with PPSSPP's PrxDecrypter (same call as sceKernelModule.cpp).
//     decrypt_prx <in.prx> <out.elf>
#include <cstdio>
#include <cstring>
#include <vector>
#include <zlib.h>

#include "Core/ELF/PrxDecrypter.h"

int main(int argc, char **argv) {
	if (argc < 3) {
		fprintf(stderr, "usage: decrypt_prx in out\n");
		return 1;
	}
	FILE *f = fopen(argv[1], "rb");
	if (!f) return 1;
	std::vector<u8> d;
	u8 buf[65536];
	size_t n;
	while ((n = fread(buf, 1, sizeof(buf), f)) > 0) d.insert(d.end(), buf, buf + n);
	fclose(f);
	size_t off = 0;
	if (d.size() > 0x40 && memcmp(d.data(), "~SCE", 4) == 0) {
		u32 hs;
		memcpy(&hs, d.data() + 4, 4);
		off = hs;
	}
	const u8 *in = d.data() + off;
	if (memcmp(in, "~PSP", 4) != 0) {
		fprintf(stderr, "not ~PSP\n");
		return 1;
	}
	const PSP_Header *head = (const PSP_Header *)in;
	u32 maxSize = head->elf_size > head->psp_size ? head->elf_size : head->psp_size;
	std::vector<u8> out(maxSize + 0x1000);
	int sz = pspDecryptPRX(in, out.data(), head->psp_size, nullptr, nullptr);
	if (sz <= 0) {
		fprintf(stderr, "decrypt failed (%d)\n", sz);
		return 2;
	}
	if (head->comp_attribute & 1) {
		std::vector<u8> dec(head->elf_size + 0x1000);
		z_stream s = {};
		inflateInit2(&s, 16 + MAX_WBITS);
		s.next_in = out.data();
		s.avail_in = sz;
		s.next_out = dec.data();
		s.avail_out = (uInt)dec.size();
		int r = inflate(&s, Z_FINISH);
		inflateEnd(&s);
		if (r != Z_STREAM_END) {
			fprintf(stderr, "compressed with something other than gzip (%d)\n", r);
			return 3;
		}
		out.assign(dec.begin(), dec.begin() + s.total_out);
		sz = (int)s.total_out;
	}
	f = fopen(argv[2], "wb");
	fwrite(out.data(), 1, sz, f);
	fclose(f);
	printf("%s: %d bytes, module %s, comp %x\n", argv[1], sz, head->modname, head->comp_attribute);
	return 0;
}

// Logging symbols PrxDecrypter.cpp references.
#include "Common/Log.h"
static bool g_logOff = false;
bool *g_bLogEnabledSetting = &g_logOff;
LogChannel g_log[(size_t)Log::NUMBER_OF_LOGS];
void GenericLog(Log type, LogLevel level, const char *file, int line, const char *fmt, ...) {}
