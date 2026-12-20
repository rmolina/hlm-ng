#!/usr/bin/env bash
# Select the additions to NGIAB's Python 3.11 environment for the offline case.
set -euo pipefail

out=/runtime/noaa
site=lib/python3.11/site-packages
mkdir -p "$out/engine/$site"
cd /opt/noaa
cp -a NextGen_Forcings_Engine_BMI "$out/"
tar -xOzf ./*.tar.gz --wildcards --no-wildcards-match-slash 'ngen-forcing-*/LICENSE' > "$out/LICENSE"

# NOAA imports Dask and s3fs even for local NetCDF files. The AWS clients
# require python-dateutil < 3. Keep that version private to the NOAA process.
cd "/opt/noaa/engine/$site"
for package in esmpy mpi4py dask partd locket importlib_metadata lazy_importer zipp \
               s3fs aiobotocore aioitertools botocore jmespath urllib3; do
    cp -a "$package" "$package"-*.dist-info "$out/engine/$site/"
done
cp -a dateutil python_dateutil-*.dist-info "$out/engine/$site/"
# Botocore loads these service definitions directly from .json.gz files.
gzip -n "$out/engine/$site"/botocore/data/*/*/{service-2,endpoint-rule-set-1}.json

# ESMPy loads the fully linked library using the absolute path in esmf.mk.
# This single-process CPU example only needs the local UCX transport.
cd /opt/noaa/engine
cp -a --parents lib/esmf.mk lib/libesmf_fullylinked.so lib/ucx/libuct_cma.so* \
    share/ucx share/licenses "$out/engine/"
ldd lib/libesmf_fullylinked.so "$site"/mpi4py/MPI.*.so \
    | awk '$3 ~ /^\/opt\/noaa\/engine\/lib\// {print $1}' | sort -u \
    | while read -r library; do
        # Use NGIAB's matching OpenSSL pair regardless of Python import order.
        case "$library" in libssl.so.3|libcrypto.so.3) continue ;; esac
        cp -L "lib/$library" "$out/engine/lib/"
    done
