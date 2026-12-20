#!/usr/bin/env bash
# Restore the two versioned input archives into a new case directory.
set -euo pipefail
if [[ $# != 1 ]]; then
    echo "Usage: $0 NEW_CASE_DIRECTORY" >&2
    exit 2
fi
here=$(cd "$(dirname "$0")" && pwd)
(cd "$here" && sha256sum --check SHA256SUMS)
mkdir -- "$1"
for archive in domain forcings; do
    tar --extract --xz --keep-old-files --no-same-owner \
        --file="$here/$archive.tar.xz" --directory="$1"
done
