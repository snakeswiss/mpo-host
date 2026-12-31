// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (c) 2026- SaveMGO.
#if defined(__APPLE__)
// macOS only declares the ucontext routines (with the full ucontext_t) under _XOPEN_SOURCE;
// _DARWIN_C_SOURCE keeps MAP_ANONYMOUS / MAP_NORESERVE visible.
#define _XOPEN_SOURCE 600
#define _DARWIN_C_SOURCE
#endif

#include "fiber.h"

#include <cstdio>
#include <cstdint>
#include <cstdlib>

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

namespace rc {

struct Fiber {
	void *handle = nullptr;
	FiberFn fn = nullptr;
	void *arg = nullptr;
	bool owned = false;
};

static VOID CALLBACK fiber_trampoline(LPVOID p) {
	Fiber *f = (Fiber *)p;
	f->fn(f->arg);
	fprintf(stderr, "recomp: fiber function returned\n");
	abort();
}

Fiber *fiber_from_thread() {
	static thread_local Fiber *self = nullptr;
	if (!self) {
		self = new Fiber();
		self->handle = ConvertThreadToFiberEx(nullptr, FIBER_FLAG_FLOAT_SWITCH);
		if (!self->handle)
			self->handle = GetCurrentFiber();
	}
	return self;
}

Fiber *fiber_create(FiberFn fn, void *arg, size_t stackSize) {
	Fiber *f = new Fiber();
	f->fn = fn;
	f->arg = arg;
	f->owned = true;
	f->handle = CreateFiberEx(64 * 1024, stackSize, FIBER_FLAG_FLOAT_SWITCH, fiber_trampoline, f);
	if (!f->handle) {
		fprintf(stderr, "recomp: CreateFiberEx failed\n");
		abort();
	}
	return f;
}

void fiber_switch(Fiber *from, Fiber *to) {
	(void)from;
	SwitchToFiber(to->handle);
}

void fiber_destroy(Fiber *f) {
	if (f->owned && f->handle)
		DeleteFiber(f->handle);
	delete f;
}

}  // namespace rc

#else
#include <sys/mman.h>
#include <ucontext.h>

namespace rc {

struct Fiber {
	ucontext_t ctx;
	FiberFn fn = nullptr;
	void *arg = nullptr;
	void *stack = nullptr;
	size_t stackSize = 0;
};

static void fiber_trampoline(unsigned lo, unsigned hi) {
	Fiber *f = (Fiber *)(((uintptr_t)hi << 32) | (uintptr_t)lo);
	f->fn(f->arg);
	fprintf(stderr, "recomp: fiber function returned\n");
	abort();
}

Fiber *fiber_from_thread() {
	static thread_local Fiber *self = nullptr;
	if (!self) {
		self = new Fiber();
		getcontext(&self->ctx);
	}
	return self;
}

Fiber *fiber_create(FiberFn fn, void *arg, size_t stackSize) {
	Fiber *f = new Fiber();
	f->fn = fn;
	f->arg = arg;
	f->stackSize = stackSize;
	f->stack = mmap(nullptr, stackSize, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0);
	if (f->stack == MAP_FAILED) {
		fprintf(stderr, "recomp: fiber stack mmap failed\n");
		abort();
	}
	getcontext(&f->ctx);
	f->ctx.uc_stack.ss_sp = f->stack;
	f->ctx.uc_stack.ss_size = stackSize;
	f->ctx.uc_link = nullptr;
	uintptr_t p = (uintptr_t)f;
	makecontext(&f->ctx, (void (*)())fiber_trampoline, 2, (unsigned)(p & 0xFFFFFFFF), (unsigned)(p >> 32));
	return f;
}

void fiber_switch(Fiber *from, Fiber *to) {
	swapcontext(&from->ctx, &to->ctx);
}

void fiber_destroy(Fiber *f) {
	if (f->stack)
		munmap(f->stack, f->stackSize);
	delete f;
}

}  // namespace rc
#endif
