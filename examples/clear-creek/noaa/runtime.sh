# Shared by the host launcher and the self-contained image.
# Keep the NOAA Python path and ESMF settings local to the forcing process.
noaa_python=(env PYTHONPATH="$NOAA_BMI" PYTHONNOUSERSITE=1
    ESMFMKFILE="$NOAA_ENV/lib/esmf.mk" WGRIB2=/usr/bin/false
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 TZ=UTC "${NOAA_PYTHON:-$NOAA_ENV/bin/python}" -B)

# Call from the output directory with the example and data directories.
start_rain() {
    # One process computes the rain field for all divides. The BMI clients
    # inside NGIAB request their hillslope rates through the shared rain.sock.
    echo "Hourly NOAA progress in $PWD/forcing.log"
    "${noaa_python[@]}" -u "$1/forcing.py" "$2" >forcing.log 2>&1 &
    rain_pid=$!

    # Stop the server if startup fails or NextGen exits before the last request.
    stop_rain() {
        kill "$rain_pid" 2>/dev/null || true
        wait "$rain_pid" 2>/dev/null || true
        if [[ ! -f rain.npy ]]; then tail -20 forcing.log >&2; fi
    }
    trap stop_rain EXIT

    # Give the engine up to two minutes to load the mesh and open its socket.
    for i in {1..120}; do
        if [[ -S rain.sock ]]; then break; fi
        kill -0 "$rain_pid" || exit 1
        sleep 1
    done
    if [[ ! -S rain.sock ]]; then
        echo "Timed out waiting for the NOAA engine" >&2
        exit 1
    fi
}

# Wait for the last field before reading the routed output.
finish_rain() {
    wait "$rain_pid"
    trap - EXIT
    "${noaa_python[@]}" "$1/gages.py" "$PWD"
}
