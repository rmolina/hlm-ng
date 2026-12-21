# Clear Creek, Iowa

Both examples run 168 hourly intervals in NextGen. Each of the 34
divides contains its own hillslope–link network. The two cases share
1,653 hillslopes, the forcing mesh, PET settings and t-route network.

| Example | Week in 2021, starting and ending at 00:00 UTC | Initial conditions |
| --- | --- | --- |
| [Model 252 · Summer rainfall](model252/README.md) | 12–19 July | Warmed HLM and t-route restart |
| [Model 400 · Spring snowmelt](model400/README.md) | 3–10 March | Warmed HLM and t-route restart |

**For the simplest setup, [build and run the Docker image](../../docker/README.md).**
It includes the NOAA engine and patched PET. The instructions below use a
host installation of the forcing engine with an existing NGIAB image.

## Run from the archived inputs

The [bundled archives](data/README.md) supply both cases in about 1.5 MB.
You can skip the two-year July warm-up and the 15 GB Hydrography90m download.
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
"$example/data/unpack.sh" model252 "$work/july-2021"
"$example/data/unpack.sh" model400 "$work/march-2021"
```

The unpacker checks the three SHA-256 digests for each case.
You can edit the extracted inputs without changing the archives. Save
anything you want to keep outside `/tmp`.

### Install and check NOAA forcing

The [installer](noaa/README.md) downloads the pinned engine from GitHub
and creates a separate Python environment beside the case. The launcher
finds both automatically. To [reuse an existing installation](noaa/README.md#reuse-an-installation),
set the two paths there and skip the first command.

```bash
"$example/noaa/install.sh" "$work/noaa"
"$example/model252/run.sh" --check-noaa "$work/july-2021"
"$example/model400/run.sh" --check-noaa "$work/march-2021"
```

Look for `NOAA check passed` after each two-hour check.
The check runs on the host without Docker or PET.

### Build PET and run

If the pinned NGIAB image is missing, fetch it once with

```bash
docker pull awiciroh/ciroh-ngen-image@sha256:d5ee1a6c15c025f9be2f9ce140dd9cdc2e933bc30f531a41f180d45b15c8ab17
```

Build the corrected library once. Run either or both weeks.

```bash
"$example/pet/build.sh" "$work/pet-build"
export PET_BUILD="$work/pet-build"
"$example/model252/run.sh" "$work/july-2021" "$work/july-results"
"$example/model400/run.sh" "$work/march-2021" "$work/march-results"
```

If you already have a [tested PET build](pet/README.md), skip the build
and set `PET_BUILD` to its directory. For another run in the same shell,
repeat the last command with a fresh output path.

To follow the simulated hour in a second terminal, set `work` to the printed
path and run `tail -f "$work/march-results/forcing.log"`.

For a compatibility test only, you can skip the PET build and run
`"$example/model252/run.sh" --bundled-pet "$work/july-2021" "$work/bundled"`.
The bundled library has [known calculation errors](pet/README.md).

## What runs where

- On the host, [forcing.py](forcing.py) reads hourly AORC files and uses the
  NOAA engine to interpolate precipitation and, for Model 400, temperature
  onto the hillslope mesh. [rain.py](rain.py) supplies arrays in link
  order to each divide over a local Unix socket.
- Inside NGIAB, NextGen runs Penman–Monteith PET once per divide.
  By default the launcher mounts NOAA PET `6c410f2` with
  a [wind-height patch](pet/restore-height.patch) over the bundled `1eb7bd7`
  library. The installed Docker image stays unchanged. The output file
  `pet-mode.txt` records the mode used.
- NextGen loads the local HLM package sources. Each divide returns one
  runoff depth per hour. t-route routes the contributions between divides.

## Read the results

Open `discharge.html` in a browser to compare the two simulated hydrographs.
The page works offline. Use the slider or arrow keys to inspect any hour.
For the interactive NGIAB map, run `bash visualize.sh` in the results
directory on the Docker host. See the [map instructions](../../docker/README.md#explore-the-map).

Open `gages.csv` in the chosen output directory. It lists each hourly
interval end in UTC and simulated discharge in m³/s at Oxford
(`wb-1091166`) and Coralville (`wb-1091169`). See the results for
[July](model252/README.md) and [March](model400/README.md).

The `troute/` NetCDF file contains 168 hours of discharge for all 34
reaches. The `ngen/` directory contains divide and nexus CSV files.
This version of NextGen also updates the land models at the end time,
so the divide files and `rain.npy` contain 169 updates.
