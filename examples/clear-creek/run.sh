#!/usr/bin/env bash
# Run Clear Creek with a local NOAA forcing engine and an existing NGIAB image.
# Use patched PET by default. The image stays unchanged.
set -euo pipefail

usage() {
    echo "Usage: $0 model252|model400 [--bundled-pet] DATA_DIRECTORY NEW_OUTPUT_DIRECTORY" >&2
    echo "       $0 model252|model400 --check-noaa DATA_DIRECTORY" >&2
    exit 2
}

# Older July launchers omit the model name and keep the realization
# beside the launcher. Continue to accept those prepared cases read-only.
model=model252
if [[ ${1:-} =~ ^model(252|400)$ ]]; then model=$1; shift; fi
pet=patched
check_noaa=false
case ${1:-} in
    --check-noaa)  [[ $# == 2 ]] || usage; check_noaa=true; shift ;;
    --bundled-pet) [[ $# == 3 ]] || usage; pet=bundled; shift ;;
    --*) usage ;;
    *) [[ $# == 2 ]] || usage ;;
esac

# Resolve paths before switching to the new output directory.
here=$(cd "$(dirname "$0")" && pwd)
packages=$(realpath "$here/../../packages")
data=$(realpath "$1")
case_mount=(-v "$data:/case/data:ro")
export CASE_REALIZATION="$data/realization.json"
if [[ $model == model252 && ! -e $CASE_REALIZATION ]]; then
    export CASE_REALIZATION="$here/model252/realization.json"
    case_mount=()
    for input in config.yml mesh.nc mapping.npz fabric.gpkg forcings.nc channels.csv hlm pet; do
        [[ -e $data/$input ]] || { echo "Missing $data/$input" >&2; exit 1; }
        case_mount+=(-v "$data/$input:/case/data/$input:ro")
    done
    for input in realization.json troute.yaml; do
        case_mount+=(-v "$here/model252/$input:/case/data/$input:ro")
    done
fi
if ! grep -Fq "hlm_models.$model.BmiHlm" "$CASE_REALIZATION"; then
    echo "Unpack the $model data for this launcher." >&2
    exit 1
fi
image=awiciroh/ciroh-ngen-image@sha256:d5ee1a6c15c025f9be2f9ce140dd9cdc2e933bc30f531a41f180d45b15c8ab17

# The host processes AORC NetCDF files. It needs ESMF, but never runs wgrib2.
# Look beside the case directory unless the user supplies other NOAA paths.
noaa=$(dirname "$data")/noaa
NOAA_ENV=$(realpath -m "${NOAA_ENV:-$noaa/engine}")
NOAA_BMI=$(realpath -m "${NOAA_BMI:-$noaa/NextGen_Forcings_Engine_BMI}")
source "$here/noaa/runtime.sh"
if [[ ! -x $NOAA_ENV/bin/python || ! -f $NOAA_ENV/lib/esmf.mk || ! -d $NOAA_BMI/NextGen_Forcings_Engine ]]; then
    echo "See $here/noaa/README.md to install NOAA or set NOAA_ENV and NOAA_BMI." >&2
    exit 1
fi
if $check_noaa; then
    exec "${noaa_python[@]}" "$here/forcing.py" "$data" --check
fi
for input in fabric.gpkg forcings.nc channels.csv mapping.npz config.yml mesh.nc; do
    if [[ ! -f $data/$input ]]; then echo "Missing $data/$input" >&2; exit 1; fi
done

# Both modes use the same realization. Only the default overrides the target
# of the image's libpetbmi.so link. Never fall back silently to bundled PET.
pet_mount=()
if [[ $pet == patched ]]; then
    library_dir=$data
    pet_sha256=860c221465462d1b874c64f4caf96c2d4ac363e8f9891899a6fbc5d9122b4c06
    # A local build can differ across compilers. Its BMI test must pass
    # before pet/build.sh writes the checksum.
    if [[ -n ${PET_BUILD:-} ]]; then
        library_dir=$(realpath "$PET_BUILD")
        read -r pet_sha256 _ < "$library_dir/libpetbmi.sha256"
    fi
    if [[ ! -f $library_dir/libpetbmi.so ]]; then
        echo "Missing patched PET library. See $here/pet/README.md to build it." >&2
        exit 1
    fi
    echo "$pet_sha256  $library_dir/libpetbmi.so" | sha256sum -c -
    pet_mount=(-v "$library_dir/libpetbmi.so:/dmod/shared_libs/libpetbmi.so.1.0.0:ro")
else
    echo "Warning: bundled PET has known calculation errors. Use only for compatibility testing." >&2
fi

# A fresh directory keeps each run's files and local socket separate.
mkdir "$2"
cd "$2"
mkdir ngen troute
echo "$pet" >pet-mode.txt
echo "$model" >model.txt

start_rain "$here" "$data"

# Mount the local Python sources and inputs read-only. Only the output
# directory needs write access. The socket works with networking disabled.
# Create the t-route restart inside NGIAB with its own pandas version,
# then pass the same GeoPackage for both divides and nexuses to NextGen.
docker run --rm --network none --pull never --user "$(id -u):$(id -g)" \
    -e HOME=/tmp -e PYTHONPATH=/example:/hlm-ng:/hlm-models \
    -e HLM_NG_SOLVER=scipy -e OMP_NUM_THREADS=1 -e OPENBLAS_NUM_THREADS=1 \
    -v "$packages/hlm-ng/src:/hlm-ng:ro" -v "$packages/hlm-models/src:/hlm-models:ro" \
    -v "$here:/example:ro" \
    "${case_mount[@]}" -v "$PWD:/case/outputs" -w /case \
    "${pet_mount[@]}" \
    --entrypoint /bin/bash "$image" /example/nextgen.sh 2>&1 | tee ngen.log

finish_rain "$here"
"${noaa_python[@]}" "$here/report.py" "$data" "$(dirname "$CASE_REALIZATION")"
