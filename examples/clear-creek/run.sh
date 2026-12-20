#!/usr/bin/env bash
# Run Clear Creek with a local NOAA forcing engine and an existing NGIAB image.
# Mount the patched PET library for this run only. The image stays unchanged.
set -euo pipefail

if [[ $# != 2 ]]; then
    echo "Usage: $0 DATA_DIRECTORY NEW_OUTPUT_DIRECTORY" >&2
    exit 2
fi

# Resolve paths before switching to the new output directory.
here=$(cd "$(dirname "$0")" && pwd)
packages=$(realpath "$here/../../packages")
data=$(realpath "$1")
image=awiciroh/ciroh-ngen-image@sha256:d5ee1a6c15c025f9be2f9ce140dd9cdc2e933bc30f531a41f180d45b15c8ab17

# The host processes AORC NetCDF files. It needs ESMF, but never runs wgrib2.
# Look beside the case directory unless the user supplies other NOAA paths.
noaa=$(dirname "$data")/noaa
NOAA_ENV=$(realpath "${NOAA_ENV:-$noaa/engine}")
NOAA_BMI=$(realpath "${NOAA_BMI:-$noaa/NextGen_Forcings_Engine_BMI}")
export ESMFMKFILE="$NOAA_ENV/lib/esmf.mk" WGRIB2=/usr/bin/false
export PYTHONPATH="$NOAA_BMI" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 TZ=UTC
if [[ ! -x $NOAA_ENV/bin/python || ! -f $ESMFMKFILE || ! -d $NOAA_BMI/NextGen_Forcings_Engine ]]; then
    echo "Set NOAA_ENV and NOAA_BMI to the NOAA environment and BMI source directories." >&2
    exit 1
fi
for input in fabric.gpkg forcings.nc channels.csv mapping.npz config.yml mesh.nc libpetbmi.so; do
    if [[ ! -f $data/$input ]]; then echo "Missing $data/$input" >&2; exit 1; fi
done

# Require the build that restores the configured wind measurement height after
# each PET update. The realization loads it through the image's libpetbmi.so link.
pet_sha256=860c221465462d1b874c64f4caf96c2d4ac363e8f9891899a6fbc5d9122b4c06
echo "$pet_sha256  $data/libpetbmi.so" | sha256sum -c -

# A fresh directory keeps each run's files and local socket separate.
mkdir "$2"
cd "$2"
mkdir ngen troute

# One host process computes the rain field for all divides. The BMI clients
# inside NGIAB request their hillslope rates through the shared rain.sock.
echo "Hourly NOAA progress in $PWD/forcing.log"
"$NOAA_ENV/bin/python" -Bu "$here/forcing.py" "$data" >forcing.log 2>&1 &
pid=$!

# Stop the server if startup fails or NextGen exits before the last request.
cleanup() {
    kill "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
    if [[ ! -f rain.npy ]]; then tail -20 forcing.log >&2; fi
}
trap cleanup EXIT

# Give the engine up to two minutes to load the mesh and open its socket.
for i in {1..120}; do
    if [[ -S rain.sock ]]; then break; fi
    kill -0 "$pid" || exit 1
    sleep 1
done
if [[ ! -S rain.sock ]]; then
    echo "Timed out waiting for the NOAA engine" >&2
    exit 1
fi

# Mount the local Python sources and inputs read-only. Only the output
# directory needs write access. The socket works with networking disabled.
# Create the t-route restart inside NGIAB with its own pandas version,
# then pass the same GeoPackage for both divides and nexuses to NextGen.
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

# Wait for NOAA to finish writing rain.npy and export the two t-route series.
wait "$pid"
trap - EXIT
"$NOAA_ENV/bin/python" -B "$here/gages.py" "$PWD"
