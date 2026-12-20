# Clear Creek, Iowa

Run Model 252 in NextGen for 12–19 July 2021, starting and ending at
00:00 UTC. The week includes the 15 July peaks at Oxford and Coralville.
The prepared case includes initial states for 1,653 hillslope–link pairs
and 34 t-route reaches. You can start directly on 12 July.

## Run from the archived inputs

**Use the [bundled archives](data/README.md) to reproduce this run.** They
include all 243 inputs in 1.12 MB, including the [July initial states](data/README.md#initial-states).
You can skip the two-year warm-up and the 15 GB Hydrography90m download.
The data README lists the source terms, including the noncommercial license
for Hydrography90m. The [optional rebuild guide](data/rebuild.md) explains
how to repeat the preprocessing.

Use a Linux host with Docker, an existing NGIAB image matching the digest
in [run.sh](run.sh), GNU tar with xz support, sha256sum and a local NOAA
NextGen Forcings Engine installation. The example uses [NOAA revision
5c17ceb](https://github.com/NOAA-OWP/ngen-forcing/tree/5c17ceb95babc72d95fdf2c2516eaece6d189d75/NextGen_Forcings_Engine_BMI).
Building [patched PET](pet/README.md) requires a C/C++ toolchain, CMake,
Make, curl and patch.

From the repository root, set `noaa` to the directory containing the
Python environment and BMI source. Adjust the two paths if you installed
them separately.

```bash
noaa=/path/to/hlm-ng-domain/noaa
export NOAA_ENV="$noaa/engine"
export NOAA_BMI="$noaa/NextGen_Forcings_Engine_BMI"

example=./examples/clear-creek
work=$(mktemp -d /tmp/clear-creek.XXXXXXXX)
echo "$work"
"$example/data/unpack.sh" "$work/july-2021"
"$example/pet/build.sh" "$work/pet-build"
export PET_BUILD="$work/pet-build"
"$example/run.sh" "$work/july-2021" "$work/results"
```

The unpacker checks both SHA-256 digests and creates a new case directory.
You can edit the extracted inputs without changing the archives. For
another run in the same shell, repeat the last command with a fresh output
path. Save anything you want to keep outside `/tmp`.

To follow the simulated hour in a second terminal, set `work` to the printed
path and run `tail -f "$work/results/forcing.log"`.

For a compatibility test only, you can skip the PET build and run
`"$example/run.sh" --bundled-pet "$work/july-2021" "$work/bundled"`.
The bundled library has [known calculation errors](pet/README.md).

### Reuse an existing local installation

If you already have an extracted case with the tested `libpetbmi.so` and a
sibling `noaa/` installation, you can run directly from those directories.
In a fresh shell, the launcher discovers both dependencies automatically.

```bash
root=/path/to/hlm-ng-domain
work=$(mktemp -d /tmp/clear-creek.XXXXXXXX)
echo "$work"
./examples/clear-creek/run.sh "$root/july-2021" "$work/results"
```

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

Compare values at the precision shown. Small floating-point differences
can occur between runs. If the peaks differ, check that `pet-mode.txt`
contains `patched` and that you used the unedited inputs.

The `troute/` NetCDF file contains 168 hours of discharge for all 34
reaches. The `ngen/` directory contains divide and nexus CSV files.
This version of NextGen also updates the land models at the end time,
so the divide files and `rain.npy` contain 169 updates.
