# Clear Creek, Iowa

Run Model 252 in NextGen for 12–19 July 2021, starting and ending at
00:00 UTC. The week includes the 15 July peaks at Oxford and Coralville.
The prepared case includes initial states for 1,653 hillslope–link pairs
and 34 t-route reaches. You can start directly on 12 July.

**For the simplest setup, [build and run the Docker image](../../docker/README.md).**
It includes the NOAA engine and patched PET. The instructions below use a
host installation of the forcing engine with an existing NGIAB image.

## Run from the archived inputs

**Use the [bundled archives](data/README.md) to reproduce this run.** They
include all 243 inputs in 1.12 MB, including the [July initial states](data/README.md#initial-states).
You can skip the two-year warm-up and the 15 GB Hydrography90m download.
The data README lists the source terms, including the noncommercial license
for Hydrography90m. The [optional rebuild guide](data/rebuild.md) explains
how to repeat the preprocessing.

Use Linux x86-64 with Bash, GNU tar, gzip, xz, sha256sum, curl and
[micromamba](https://mamba.readthedocs.io/en/latest/installation/micromamba-installation.html).
These are enough to install and check the NOAA NextGen Forcings Engine.
Allow about 2.5 GB of free space for its environment and package cache.
The full run also requires Docker, the pinned NGIAB image and a C/C++
toolchain, CMake, Make and patch to build [patched PET](pet/README.md).

### Prepare the inputs

Run these commands from the repository root in the same Bash session.
The archives include the weather, networks and initial states.

```bash
example=./examples/clear-creek
work=$(mktemp -d /tmp/clear-creek.XXXXXXXX)
echo "$work"
"$example/data/unpack.sh" "$work/july-2021"
```

The unpacker checks both SHA-256 digests and creates `$work/july-2021`.
You can edit the extracted inputs without changing the archives. Save
anything you want to keep outside `/tmp`.

### Install and check NOAA rainfall

The [installer](noaa/README.md) downloads the pinned engine from GitHub
and creates a separate Python environment beside the case. The launcher
finds both automatically. To [reuse an existing installation](noaa/README.md#reuse-an-installation),
set the two paths there and skip the first command.

```bash
"$example/noaa/install.sh" "$work/noaa"
"$example/run.sh" --check-noaa "$work/july-2021"
```

Look for `NOAA check passed` after two hours of simulated rainfall.
The check runs on the host without Docker or PET.

### Build PET and run

If the pinned NGIAB image is missing, fetch it once with

```bash
docker pull awiciroh/ciroh-ngen-image@sha256:d5ee1a6c15c025f9be2f9ce140dd9cdc2e933bc30f531a41f180d45b15c8ab17
```

Build the corrected library and run the week with

```bash
"$example/pet/build.sh" "$work/pet-build"
export PET_BUILD="$work/pet-build"
"$example/run.sh" "$work/july-2021" "$work/results"
```

If you already have a [tested PET build](pet/README.md), skip the build
and set `PET_BUILD` to its directory. For another run in the same shell,
repeat the last command with a fresh output path.

To follow the simulated hour in a second terminal, set `work` to the printed
path and run `tail -f "$work/results/forcing.log"`.

For a compatibility test only, you can skip the PET build and run
`"$example/run.sh" --bundled-pet "$work/july-2021" "$work/bundled"`.
The bundled library has [known calculation errors](pet/README.md).

## What runs where

- On the host, [forcing.py](forcing.py) reads hourly AORC files and uses the
  NOAA engine to interpolate precipitation onto the hillslope mesh.
  [rain.py](rain.py) delivers one rate per hillslope to each divide over
  a local Unix socket.
- Inside NGIAB, the [realization](realization.json) runs Penman–Monteith PET
  once per divide. By default the launcher mounts NOAA PET `6c410f2` with
  a [wind-height patch](pet/restore-height.patch) over the bundled `1eb7bd7`
  library. The installed Docker image stays unchanged. The output file
  `pet-mode.txt` records the mode used.
- NextGen loads the local HLM package sources and advances one Model 252
  network per divide. Each network returns one runoff depth per hour.
  [t-route](troute.yaml) routes those contributions through the reaches.

## Read the results

Start with `$work/results/gages.csv`. It contains the hourly interval end
in UTC and simulated discharge in m³/s at Oxford (`wb-1091166`) and
Coralville (`wb-1091169`). The launcher also prints each peak and its time.

With the supplied initial states and weather, the pinned NGIAB image,
the NOAA engine revision above and patched PET, expect these simulated
values over the 168 hourly intervals in `gages.csv`.

| Gage | Weekly mean (m³/s) | Peak (m³/s) | Peak time (UTC) |
| --- | ---: | ---: | --- |
| Oxford | 1.28831 | 13.78551 | 15 July 2021, 14:00 |
| Coralville | 1.99228 | 15.51306 | 15 July 2021, 18:00 |

Compare values at the precision shown. Repeated t-route runs with identical
inflows and restart files differed by up to 1.17 × 10⁻⁷ m³/s in our tests.
Both peak magnitudes and times agreed. If the peaks differ, check that `pet-mode.txt`
contains `patched` and that you used the unedited inputs.

The `troute/` NetCDF file contains 168 hours of discharge for all 34
reaches. The `ngen/` directory contains divide and nexus CSV files.
This version of NextGen also updates the land models at the end time,
so the divide files and `rain.npy` contain 169 updates.
