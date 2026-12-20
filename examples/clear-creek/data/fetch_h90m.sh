#!/usr/bin/env bash
# Download only the two vector layers needed for Clear Creek. About 15 GB.
set -euo pipefail
if [[ $# != 1 ]]; then
    echo "Usage: $0 TILE_DIRECTORY" >&2
    exit 2
fi

mkdir -p -- "$1"
cd -- "$1"
base='https://public.igb-berlin.de/index.php/s/agciopgzXjWswF4/download?path=%2F'

fetch_layer() {
    local layer=$1 file=$2 bytes=$3
    local part="$file.part"
    if [[ -e $file ]]; then
        if [[ $(stat -c %s "$file") != "$bytes" ]]; then
            echo "Unexpected size for $file. Choose another tile directory." >&2
            return 1
        fi
        echo "Using $file"
        return
    fi
    # Keep partial files across interruptions. The server supports byte ranges.
    curl --fail --location --retry 3 --continue-at - --output "$part" \
        "${base}${layer}&files=$file"
    if [[ $(stat -c %s "$part") != "$bytes" ]]; then
        echo "Unexpected size for $part. Check the Hydrography90m layer index." >&2
        return 1
    fi
    mv -- "$part" "$file"
}

fetch_layer 'r.stream.order%2Forder_vect_tiles20d' order_vect_segment_h08v04.gpkg 6220365824
fetch_layer 'r.watershed%2Fsub_catchment_tiles20d' sub_catchment_h08v04.gpkg 8779739136
