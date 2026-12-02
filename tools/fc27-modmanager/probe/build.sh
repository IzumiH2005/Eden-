#!/bin/sh
# Build the probe module: sh build.sh <out-dir>   (needs clang and ld.lld)
set -e
here=$(cd "$(dirname "$0")" && pwd); out=${1:-$here/out}; mkdir -p "$out"
CF="--target=aarch64-none-elf -march=armv8-a -O2 -fPIC -ffreestanding -fno-builtin -nostdlib -mgeneral-regs-only
    -ffixed-x18 -fno-stack-protector -fno-omit-frame-pointer -fvisibility=hidden -fno-asynchronous-unwind-tables
    -fno-unwind-tables -Wall -Wextra -Wno-unused-parameter"
clang $CF -c "$here/crt0.S" -o "$out/crt0.o"
clang $CF -c "$here/probe.c" -o "$out/probe.o"
ld.lld -shared -T "$here/module.ld" --build-id=sha1 -init=probe_init -z max-page-size=0x1000 -z norelro \
    --hash-style=sysv -z text \
    "$out/crt0.o" "$out/probe.o" -o "$out/subsdk8.elf"
python3 -I "$here/elf2nso.py" "$out/subsdk8.elf" "$out/subsdk8"
