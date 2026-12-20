#!/usr/bin/env bash
# One NOAA process supplies all divides inside this container.
set -euo pipefail

NOAA_ENV=/opt/noaa/engine
NOAA_PYTHON=/ngen/.venv/bin/python
NOAA_BMI=/opt/noaa/NextGen_Forcings_Engine_BMI:$NOAA_ENV/lib/python3.11/site-packages
source /example/noaa/runtime.sh

usage() {
    echo "Usage: clear-creek [--check]"
    echo "Mount an empty writable directory at /results for the seven-day run."
}
case "$*" in
    -h|--help) usage; exit 0 ;;
    "clear-creek --check")
        LD_LIBRARY_PATH=/dmod/shared_libs /opt/pet/check /opt/pet/test-config.txt
        exec "${noaa_python[@]}" /example/forcing.py /case/data --check ;;
    clear-creek) ;;
    *) usage >&2; exit 2 ;;
esac

cd /results
if [[ ! -w . || -n $(ls -A) ]]; then
    echo "Mount an empty directory at /results writable by UID $(id -u)." >&2
    exit 1
fi
mkdir ngen troute
echo patched >pet-mode.txt
start_rain /example /case/data
/bin/bash /example/nextgen.sh 2>&1 | tee ngen.log
finish_rain /example
