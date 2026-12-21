#!/usr/bin/env bash
# Combine the shared domain with one week's initial conditions and weather.
set -euo pipefail
if [[ $# != 2 || ! $1 =~ ^model(252|400)$ ]]; then
    echo "Usage: $0 model252|model400 NEW_CASE_DIRECTORY" >&2
    exit 2
fi
here=$(cd "$(dirname "$0")" && pwd)
model=$here/../$1
(cd "$here" && sha256sum --check SHA256SUMS)
(cd "$model/data" && sha256sum --check SHA256SUMS)
mkdir -- "$2"
for archive in "$here/domain" "$model/data/initial" "$model/data/forcings"; do
    tar --extract --xz --keep-old-files --no-same-owner \
        --file="$archive.tar.xz" --directory="$2"
done
cp "$model/parameters.json" "$2/hlm/"
cp "$model/realization.json" "$model/troute.yaml" "$2/"
