#!/bin/sh
# Builds libooz.so (the free Oodle decoder ooz, github.com/powzix/ooz) for fbnx and Peanuts Nova:
#   sh build-ooz.sh OUT_DIR [host|arm64]   (arm64 needs $ANDROID_NDK_HOME, NDK 28.2)
# kraken.cpp less its Windows main(), this folder's portable stdafx.h, sse2neon (MIT) on aarch64, and ooz_api.cpp, which exports
#   extern "C" int ooz_decompress(const unsigned char *src, size_t src_len, unsigned char *dst, size_t dst_len)
set -e
HERE=$(cd "$(dirname "$0")" && pwd); OUT=$(mkdir -p "$1" && cd "$1" && pwd); ARCH=${2:-host}
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
git -C "$W" init -q ooz && git -C "$W/ooz" fetch -q --depth 1 https://github.com/powzix/ooz 05038060aa68f9187ae9923b2388ca8db40e58d1 && git -C "$W/ooz" checkout -q FETCH_HEAD
cd "$W/ooz"
head -n 4287 kraken.cpp > kraken_lib.cpp    # the decoder, without the command-line tool after it
# a multi-array header may announce up to 63 arrays (& 0x3f) but ooz keeps them in 32-entry stack arrays: some
# Leviathan blocks of FC 27 overflow them ("stack smashing detected"), so give them room for 64
sed -i 's/entropy_array_data\[32\]/entropy_array_data[64]/; s/entropy_array_size\[32\]/entropy_array_size[64]/' kraken_lib.cpp
cp "$HERE/stdafx.h" "$HERE/ooz_api.cpp" .
SRCS="kraken_lib.cpp lzna.cpp bitknit.cpp ooz_api.cpp"
if [ "$ARCH" = arm64 ]; then
  curl -fsSL -o sse2neon.h https://raw.githubusercontent.com/DLTcollab/sse2neon/v1.8.0/sse2neon.h
  B="$ANDROID_NDK_HOME/toolchains/llvm/prebuilt/linux-x86_64/bin"
  "$B/aarch64-linux-android29-clang++" -O2 -fPIC -shared -w -fpermissive -static-libstdc++ -Wl,-z,max-page-size=16384 -Wl,-soname,libooz.so -o "$OUT/libooz.so" $SRCS
  "$B/llvm-strip" "$OUT/libooz.so"
else
  g++ -O2 -fPIC -shared -w -fpermissive -o "$OUT/libooz.so" $SRCS
fi
echo "built $OUT/libooz.so ($ARCH)"
