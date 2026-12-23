# Run Clear Creek in one container

Choose a week at the terminal. Both cases
include local AORC data, 34 hydrofabric divides and 1,653 hillslope–link
pairs. The host needs Docker and Bash on Linux x86-64.

If someone sent you a results directory, skip to [View the results](#view-the-results).

## Get the image

Pull the tested [Docker Hub image](https://hub.docker.com/r/rdmolina/hlm-ng)
once. Both simulations run offline. You can run them without checking
out this repository or installing Python.

```bash
image=rdmolina/hlm-ng:cb06904
docker pull "$image"
```

This build includes both Python packages at `0.1.0.dev10` from
[commit cb06904](https://github.com/rmolina/hlm-ng/commit/cb0690403576b883d472b7105791d97714864051).
The `dev` tag can move as development continues. For an exact copy, use
`rdmolina/hlm-ng@sha256:b54e5501d4ebfa7a2f1ccbd75e6fc573c7b0531b2e93e5a177a80447530535fa`.
The [data notices](../examples/clear-creek/data/README.md#sources-and-changes)
apply to both examples.

## Choose an example

Create a fresh output directory each time. Mount it to keep the results
after the container exits.

```bash
results=$(mktemp -d "$HOME/clear-creek.XXXXXXXX")
echo "$results"
docker run --rm -it --network none --pull never \
    --user "$(id -u):$(id -g)" \
    --mount "type=bind,src=$results,dst=/results" "$image"
```

```text
HLM-NG examples

1. Clear Creek — Model 252 — Summer rainfall
2. Clear Creek — Model 400 — Spring snowmelt
3. Open shell
```

[Model 252](../examples/clear-creek/model252/README.md) starts on 12 July.
[Model 400](../examples/clear-creek/model400/README.md) starts on 3 March.
Both run one week offline from warmed HLM and t-route states. Option 3
opens Bash in `/cases` with both example directories available.
Use `/ngen/.venv/bin/python` for the installed packages.

## View the results

Open **`discharge.html`** in the printed results directory with a browser.
This single file contains both simulated hydrographs, peak times and
weekly means. Point at the curves or use the slider to compare Oxford
and Coralville at any hour. It works offline, even without Docker.
The same values are in `gages.csv`.

### Explore the map

On the Docker host, use the same `results` variable as above, or set
it to the path of a completed run. Run

```bash
bash "$results/visualize.sh"
```

This starts a temporary [NGIAB visualizer](https://github.com/CIROH-UA/ngiab-client)
on the local machine. Docker downloads the pinned Tethys image on
first use. Map tiles need internet access. When the server is ready,
open [Clear Creek](http://127.0.0.1:8080/?model_run_id=Clear-Creek).

Select runoff depth and press **Play**. See the
[Clear Creek map guide](../examples/clear-creek/README.md#explore-the-map)
to find the gages, view PET or use another port. Press **Ctrl+C** in
the launching terminal to stop the server.

The launcher streams a copy of the required configuration, catchment
CSVs and routing NetCDF into a separate container. It binds to
`127.0.0.1` only and removes the container on exit. Keep `config/`,
`ngen/` and `troute/` with the launcher. The map shows 34 divides
and the associated reaches. Individual hillslope states are internal
to the model.

### Add the views to an earlier run

For a completed Clear Creek Docker example with `model.txt`, `gages.csv`,
`ngen/` and `troute/`, set `results` to that directory and use the updated
image. This rebuilds the viewing files without rerunning the model.

```bash
docker run --rm --network none --pull never \
    --user "$(id -u):$(id -g)" \
    --mount "type=bind,src=$results,dst=/results" "$image" report
```

Use this only with the matching Clear Creek domain and dates. A report
preserves the original discharge, including for older March runs that
started with estimated states. To use the warmed restart, run
`model400` in a new directory.

## Check the installation

You can repeat the checks at any time without an output directory.

```bash
docker run --rm --network none --pull never "$image" --check
```

For each model, the check compiles its Python equations, advances
one divide through BMI with zero inputs, checks conservation and reads
the four NextGen mass variables. The PET test repeats the same
wind inputs and checks the resulting rates.
The checks exercise a wet and a dry July hour and two March hours of
precipitation and air temperature. Look for two `NOAA check passed` messages.
See the [forcing guide](../examples/clear-creek/noaa/README.md#verify-two-hours)
for the expected warnings and checks.

## Run without a menu

Use an empty, writable directory on a local filesystem that supports Unix
sockets. The container refuses to reuse a directory containing results.
Passing your user and group IDs keeps the outputs under your ownership.

```bash
results=$(mktemp -d "$HOME/clear-creek.XXXXXXXX")
echo "$results"
docker run --rm --network none --pull never \
    --user "$(id -u):$(id -g)" \
    --mount "type=bind,src=$results,dst=/results" \
    "$image" model400
head "$results/gages.csv"
```

Use `model252` for July or `model400` for March. The earlier `clear-creek`
command and the noninteractive default select July. Pass `shell` to open
Bash explicitly with `-it`.

The launcher prints hourly progress to `forcing.log`. From a second terminal,
use `tail -f` on that file in the printed directory. The simulation takes
several minutes. Keep the output mount when using `--rm` so your results
survive container removal.

The [expected discharge](../examples/clear-creek/README.md#read-the-results)
includes the peak magnitudes and hours for Oxford and Coralville. Check
`pet-mode.txt` for `patched`. The same directory contains the 169 rainfall
fields in `rain.npy`, March temperatures in `temperature.npy`, divide and nexus CSV files in `ngen/`, and 168 hourly
flows per reach in `troute/`.

## Build once

To build from source, run these commands from the repository root
with BuildKit and internet access. Then [choose an example](#choose-an-example)
using this local tag.

```bash
image=hlm-ng:local
docker build --platform linux/amd64 -f docker/Dockerfile -t "$image" .
```

The [Dockerfile](Dockerfile) builds both Python packages, verifies the
input archives, installs NOAA's forcing engine and compiles patched PET.
It runs the [installation checks](#check-the-installation) offline.
The tested image occupies about 3.64 GB, including 3.27 GB shared with NGIAB.
The build cache requires additional space because the builder installs
the full pinned NOAA environment before selecting the runtime files.

## Inside the image

- The runtime uses the pinned NGIAB v2.1.0 image. Both `hlm-ng` and
  `hlm-models` run under its Python 3.11 environment. The [July realization](../examples/clear-creek/model252/realization.json)
  selects `BmiHlm252` and the [March realization](../examples/clear-creek/model400/realization.json)
  selects `BmiHlm400` for each of 34 divides.
- The build compiles the C++17 solver in a separate stage. The base
  environment lacks Numba. The image adds [Numba 0.65.1 and llvmlite
  0.47.0](numba.txt) and keeps NGIAB's NumPy 1.26.4. Both runs require
  the compiled solver (`HLM_NG_SOLVER=numba`).
- The [PET build](../examples/clear-creek/pet/README.md) replaces the target
  of NGIAB's `libpetbmi.so` link with NOAA revision `6c410f2` and the
  wind-height correction. The runtime test exercises this same library.
- The [NOAA engine](../examples/clear-creek/noaa/README.md) runs in a
  separate process using NGIAB's Python, NumPy, pandas, SciPy and netCDF4.
  It interpolates precipitation and, for Model 400, air temperature. Each divide receives
  its own rates through a Unix socket inside the container.
- The [entrypoint](entrypoint.sh) supports the menu and direct commands. The
  [host-based workflow](../examples/clear-creek/README.md#run-from-the-archived-inputs)
  uses the same rainfall and NextGen scripts with a local NOAA installation.

The [runtime selection script](noaa-runtime.sh) copies the NOAA source,
ESMF, MPI and extra Python dependencies into `/opt/noaa`. Only the forcing
process sees those additions, including the older `python-dateutil` required
by the AWS clients. NGIAB's own packages stay unchanged. The selection
targets this single-process, CPU-only example with local NetCDF inputs.
When changing the base image or NOAA package versions, recheck the
dependency list and repeat the week before comparing discharge.

The [input sources and terms](../examples/clear-creek/data/README.md#sources-and-changes)
also apply to the bundled example, including the noncommercial terms for
Hydrography90m. The image includes these notices in `/example/data/README.md`
and the NOAA licenses in `/opt/noaa/LICENSE` and `/opt/pet/LICENSE`.
