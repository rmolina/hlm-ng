# Run Clear Creek in one container

This image runs Model 252 from 12 July 2021 at 00:00 UTC through 19 July
at 00:00 UTC. It includes the prepared networks, hourly AORC grids and
initial states for both HLM and t-route. Docker is the only tool you need
on the host. The commands below use Bash on Linux x86-64.

## Build once

From the repository root, use a Docker installation with BuildKit and
internet access. The tag below names a local build.

```bash
image=rdmolina/ngiab-hlm:clear-creek-dev
docker build --platform linux/amd64 -f docker/Dockerfile -t "$image" .
```

The [Dockerfile](Dockerfile) builds both Python packages, verifies the
input archives, installs NOAA's forcing engine and compiles patched PET.
The build finishes by running the checks below without network access.
The tested image occupies about 4.1 GB, including 3.3 GB shared with
NGIAB. Docker also uses space for intermediate build layers.

## Check the installation

You can repeat the checks at any time without an output directory.

```bash
docker run --rm --network none --pull never "$image" clear-creek --check
```

The PET test repeats the same wind inputs and checks the resulting rates.
The rainfall test advances NOAA through one wet hour and one dry hour.
Look for `NOAA check passed` after the PET rates and two UTC timestamps.
See the [forcing guide](../examples/clear-creek/noaa/README.md#verify-two-hours)
for the expected warnings and checks.

## Run the week offline

Use an empty, writable directory on a local filesystem that supports Unix
sockets. The container refuses to reuse a directory containing results.
Passing your user and group IDs keeps the outputs under your ownership.

```bash
results=$(mktemp -d "$HOME/clear-creek.XXXXXXXX")
echo "$results"
docker run --rm --network none --pull never \
    --user "$(id -u):$(id -g)" \
    --mount "type=bind,src=$results,dst=/results" \
    "$image" clear-creek
head "$results/gages.csv"
```

The launcher prints hourly progress to `forcing.log`. From a second terminal,
use `tail -f` on that file in the printed directory. The simulation takes
several minutes. Keep the output mount when using `--rm` so your results
survive container removal.

The [expected discharge](../examples/clear-creek/README.md#read-the-results)
includes the peak magnitudes and hours for Oxford and Coralville. Check
`pet-mode.txt` for `patched`. The same directory contains the 169 rainfall
fields in `rain.npy`, divide and nexus CSV files in `ngen/`, and 168 hourly
flows per reach in `troute/`.

## Inside the image

- The runtime uses the pinned NGIAB v2.1.0 image. Both `hlm-ng` and
  `hlm-models` run under its Python 3.11 environment. The bundled
  [realization](../examples/clear-creek/realization.json) selects
  `BmiHlm252` for each of 34 divides.
- The [PET build](../examples/clear-creek/pet/README.md) replaces the target
  of NGIAB's `libpetbmi.so` link with NOAA revision `6c410f2` and the
  wind-height correction. The runtime test exercises this same library.
- A separate Python environment in `/opt/noaa` runs the [NOAA engine](../examples/clear-creek/noaa/README.md).
  One process interpolates rainfall for all 1,653 hillslopes. Each divide
  receives its own rates through a Unix socket inside the container.
- The [entrypoint](entrypoint.sh) launches the example directly. The
  [host-based workflow](../examples/clear-creek/README.md#run-from-the-archived-inputs)
  uses the same rainfall and NextGen scripts with a local NOAA installation.

The [input sources and terms](../examples/clear-creek/data/README.md#sources-and-changes)
also apply to the bundled example, including the noncommercial terms for
Hydrography90m. The image includes these notices in `/case/data/README.md`
and the NOAA licenses in `/opt/noaa/LICENSE` and `/opt/pet/LICENSE`.
