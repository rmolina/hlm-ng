#!/usr/bin/env bash
# Use the image's NGIAB and data with the current checkout's Python packages.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
if [[ $# != 1 || ! $1 =~ ^model(252|400)$ ]]; then
    echo "Usage: $0 model252|model400" >&2
    exit 2
fi

# SciPy runs the mounted sources without a platform-specific extension.
exec docker run --rm --network none --cap-drop=ALL --security-opt no-new-privileges \
    --workdir /tmp --env HLM_NG_SOLVER=scipy \
    --env PYTHONPATH=/demo:/framework:/models:/example \
    --mount "type=bind,source=$root/packages/hlm-ng/src,target=/framework,readonly" \
    --mount "type=bind,source=$root/packages/hlm-models/src,target=/models,readonly" \
    --mount "type=bind,source=$here/feedback.py,target=/demo/feedback.py,readonly" \
    --entrypoint /bin/bash rdmolina/hlm-ng:cb06904 -euc '
        /ngen/.venv/bin/python /demo/feedback.py "$1"
        exec /dmod/bin/ngen-serial data/fabric.gpkg all data/fabric.gpkg all data/realization.json
    ' feedback "$1"
