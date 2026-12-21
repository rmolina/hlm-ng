#!/usr/bin/env bash
# Both launchers provide the same /case layout inside NGIAB.
set -euo pipefail
cd "${CASE_DIR:-/case}"
/ngen/.venv/bin/python /example/restart.py
exec /dmod/bin/ngen-serial data/fabric.gpkg all data/fabric.gpkg all data/realization.json
