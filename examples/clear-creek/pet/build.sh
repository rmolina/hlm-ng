#!/usr/bin/env bash
# Build and exercise NOAA BMI PET in a new directory outside the case.
set -euo pipefail
if [[ $# -lt 1 || $# -gt 2 ]]; then
    echo "Usage: $0 NEW_BUILD_DIRECTORY [NOAA_SOURCE_TAR_GZ]" >&2
    exit 2
fi
here=$(cd "$(dirname "$0")" && pwd)
revision=6c410f2a8bc843043ad25e13239928031b8c5e64
digest=87a4adb1c75b8b2091600665bc894f2e2c8b3bf84e4f45940ba8bf57d3e727de
mkdir "$1"
out=$(realpath "$1")
if [[ $# == 2 ]]; then
    archive=$(realpath "$2")
else
    archive="$out/$revision.tar.gz"
    curl -fsSL --retry 2 "https://codeload.github.com/NOAA-OWP/evapotranspiration/tar.gz/$revision" -o "$archive"
fi
echo "$digest  $archive" | sha256sum --check

cd "$out"
mkdir source
tar -xzf "$archive" --strip-components=1 -C source
patch --batch --fuzz=0 -p1 -d source < "$here/restore-height.patch"
cmake -S source -B cmake -DCMAKE_BUILD_TYPE=Release
cmake --build cmake --target petbmi

# Check the compiled library before recording its machine-specific checksum.
cc -std=c99 -Wall -Wextra -Isource/include "$here/check.c" -Lcmake -lpetbmi -lm -o check
LD_LIBRARY_PATH="$out/cmake" ./check "$here/test-config.txt"
cp -L cmake/libpetbmi.so libpetbmi.so
sha256sum libpetbmi.so >libpetbmi.sha256
echo "Tested PET build in $out"
