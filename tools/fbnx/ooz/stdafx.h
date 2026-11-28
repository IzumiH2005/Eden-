// Portable stand-in for ooz's Windows stdafx.h (Linux, GCC/Clang, x86-64 or AArch64 with SSE2 via sse2neon not needed on x86-64)
#pragma once
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <assert.h>
#include <stdint.h>
#if defined(__x86_64__) || defined(__i386__)
#include <x86intrin.h>
#elif defined(__aarch64__)
#include "sse2neon.h"
#endif
typedef unsigned char byte;
typedef unsigned char uint8;
typedef unsigned int uint32;
typedef unsigned long long uint64;
typedef signed long long int64;
typedef signed int int32;
typedef unsigned short uint16;
typedef signed short int16;
typedef unsigned int uint;
#define __forceinline inline __attribute__((always_inline))
#define WINAPI
static inline unsigned char _BitScanReverse(unsigned long *i, unsigned long x) { if (!x) return 0; *i = 31 - __builtin_clz((unsigned)x); return 1; }
static inline unsigned char _BitScanForward(unsigned long *i, unsigned long x) { if (!x) return 0; *i = __builtin_ctz((unsigned)x); return 1; }
#ifndef _rotl
static inline uint32 _rotl(uint32 v, int n) { n &= 31; return n ? (v << n) | (v >> (32 - n)) : v; }
#endif
#define _byteswap_ushort(x) __builtin_bswap16(x)
#define _byteswap_ulong(x) __builtin_bswap32(x)
#define _byteswap_uint64(x) __builtin_bswap64(x)
