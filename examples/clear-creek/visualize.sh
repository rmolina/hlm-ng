#!/usr/bin/env bash
# Start a private, temporary NGIAB visualizer. Only send the files it reads.
set -euo pipefail
cd "$(dirname "$0")"
port=${1:-8080}
if [[ ! $port =~ ^[1-9][0-9]{0,4}$ ]] || (( port > 65535 )); then
    echo "Choose a port from 1 to 65535." >&2
    exit 2
fi
image=awiciroh/tethys-ngiab@sha256:b3dd5934b4afaf35907b16ddc72e30264e92e691bd5ec8b60b599ed97797cac7
echo "When the server is ready, open http://127.0.0.1:$port/?model_run_id=Clear-Creek"
echo "Select runoff depth and press Play. Press Ctrl+C here to stop the server."

# Streaming a snapshot allows the viewer to run as its normal user even
# when the host uses another UID or has a private results directory.
tar -cf - config/fabric.gpkg config/realization.json config/troute.yaml \
    ngen/cat-*.csv troute/troute_output_*.nc |
    docker run --rm -i --publish "127.0.0.1:$port:8080" --entrypoint bash "$image" -ec '
        run=/home/tethys/persist/ngiab_visualizer/Clear-Creek
        mkdir -p "$run/outputs"
        cd "$run"
        tar -xf -
        mv ngen troute outputs/
        python -c "from pathlib import Path
from tethysapp.ngiab import manifest
path = Path.cwd()
manifest.write(path, manifest.distill(path))"
        cd /home/tethys
        exec /usr/local/bin/serve.sh
    '
