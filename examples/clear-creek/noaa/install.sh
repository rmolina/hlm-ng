#!/usr/bin/env bash
# Install the host-side NOAA engine without modifying NGIAB or the HLM packages.
set -euo pipefail
if [[ $# -lt 1 || $# -gt 2 ]]; then
    echo "Usage: $0 NEW_DIRECTORY [NOAA_SOURCE_TAR_GZ]" >&2
    exit 2
fi
if [[ $(uname -s) != Linux || $(uname -m) != x86_64 ]]; then
    echo "The pinned micromamba environment requires Linux x86-64." >&2
    exit 1
fi
if ! command -v micromamba >/dev/null; then
    echo "Install micromamba and put it on PATH before running this script." >&2
    exit 1
fi
here=$(cd "$(dirname "$0")" && pwd)
revision=5c17ceb95babc72d95fdf2c2516eaece6d189d75
digest=88916937f53ec9edc92c8f3c894db51c348cc2090cd1f3eb0da532bf570668ea
mkdir -- "$1"
out=$(realpath "$1")
if [[ $# == 2 ]]; then
    archive=$(realpath "$2")
else
    archive="$out/$revision.tar.gz"
    curl -fsSL --retry 2 "https://codeload.github.com/NOAA-OWP/ngen-forcing/tar.gz/$revision" -o "$archive"
fi
echo "$digest  $archive" | sha256sum --check

# Only the Python BMI subtree is needed for the archived AORC NetCDF grids.
tar -xzf "$archive" --strip-components=1 -C "$out" \
    "ngen-forcing-$revision/NextGen_Forcings_Engine_BMI/NextGen_Forcings_Engine"
micromamba create --no-rc -y -p "$out/engine" -f "$here/linux-64.txt"
echo "Installed NOAA forcing engine in $out"
