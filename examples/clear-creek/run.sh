#!/usr/bin/env bash
# Local NOAA engine alongside the existing, unmodified NGIAB image.
set -euo pipefail
if [[ $# != 2 ]]; then
    echo "Usage: $0 DATA_DIRECTORY NEW_OUTPUT_DIRECTORY" >&2
    exit 2
fi
here=$(cd "$(dirname "$0")" && pwd)
packages=$(realpath "$here/../../packages")
data=$(realpath "$1")
image=awiciroh/ciroh-ngen-image@sha256:d5ee1a6c15c025f9be2f9ce140dd9cdc2e933bc30f531a41f180d45b15c8ab17
noaa=$(dirname "$data")/noaa
NOAA_ENV=$(realpath "${NOAA_ENV:-$noaa/engine}")
NOAA_BMI=$(realpath "${NOAA_BMI:-$noaa/NextGen_Forcings_Engine_BMI}")
export ESMFMKFILE="$NOAA_ENV/lib/esmf.mk" WGRIB2=/usr/bin/false
export PYTHONPATH="$NOAA_BMI" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 TZ=UTC
if [[ ! -x $NOAA_ENV/bin/python || ! -f $ESMFMKFILE || ! -d $NOAA_BMI/NextGen_Forcings_Engine ]]; then
    echo "Set NOAA_ENV and NOAA_BMI to the NOAA environment and BMI source directories." >&2
    exit 1
fi
for input in fabric.gpkg forcings.nc channels.csv mapping.npz config.yml mesh.nc reference.npz; do
    if [[ ! -f $data/$input ]]; then echo "Missing $data/$input" >&2; exit 1; fi
done
echo "860c221465462d1b874c64f4caf96c2d4ac363e8f9891899a6fbc5d9122b4c06  $data/libpetbmi.so" | sha256sum -c -
mkdir "$2"
cd "$2"
mkdir ngen troute
echo "Hourly NOAA progress in $PWD/forcing.log"
"$NOAA_ENV/bin/python" -Bu "$here/forcing.py" "$data" >forcing.log 2>&1 &
pid=$!
cleanup() {
    kill "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
    if [[ ! -f rain.npy ]]; then tail -20 forcing.log >&2; fi
}
trap cleanup EXIT
for i in {1..120}; do
    if [[ -S rain.sock ]]; then break; fi
    kill -0 "$pid" || exit 1
    sleep 1
done
if [[ ! -S rain.sock ]]; then
    echo "Timed out waiting for the NOAA engine" >&2
    exit 1
fi
docker run --rm --network none --pull never --user "$(id -u):$(id -g)" \
    -e HOME=/tmp -e PYTHONPATH=/example:/hlm-ng:/hlm-models \
    -e OMP_NUM_THREADS=1 -e OPENBLAS_NUM_THREADS=1 \
    -v "$packages/hlm-ng/src:/hlm-ng:ro" -v "$packages/hlm-models/src:/hlm-models:ro" \
    -v "$here:/example:ro" -v "$here/troute.yaml:/case/troute.yaml:ro" \
    -v "$data:/case/data:ro" -v "$PWD:/case/outputs" -w /case \
    -v "$data/libpetbmi.so:/dmod/shared_libs/libpetbmi.so.1.0.0:ro" \
    --entrypoint /bin/bash "$image" -ec \
    '/ngen/.venv/bin/python /example/restart.py && exec /dmod/bin/ngen-serial "$@"' ngen \
    data/fabric.gpkg all data/fabric.gpkg all /example/realization.json 2>&1 | tee ngen.log
wait "$pid"
trap - EXIT
"$NOAA_ENV/bin/python" -B "$here/check.py" "$data" "$PWD"
