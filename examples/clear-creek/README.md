# Clear Creek, Iowa

Both examples run 168 hourly intervals in NextGen. Each of the 34
divides contains its own hillslope–link network. The two cases share
1,653 hillslopes, the forcing mesh, PET settings and t-route network.

| Example | Week in 2021, starting and ending at 00:00 UTC | Initial conditions |
| --- | --- | --- |
| [Model 252 · Summer rainfall](model252/README.md) | 12–19 July | Warmed HLM and t-route restart |
| [Model 400 · Spring snowmelt](model400/README.md) | 3–10 March | Warmed HLM and t-route restart |

**For the simplest setup, [build and run the Docker image](../../docker/README.md).**
It includes the NOAA engine, patched PET and compiled RK45 solver.
The instructions below use a host installation of the forcing engine
with an existing NGIAB image. That image lacks Numba, so `run.sh`
uses the slower SciPy reference solver with the same hillslope equations.
Already have a results directory? [Open the hydrographs or explore the map](#read-the-results).

Both realizations enable [NextGen's water balance check](../../README.md#enable-nextgens-cumulative-check)
on the HLM module. Each hour NextGen checks cumulative water conservation
in each divide before t-route and stops if the absolute error exceeds
1e-6 mm. HLM also tracks each interval separately. Both models report
zero leakage. Model 400 includes snow in storage.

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

Both the Docker menu and the host launchers save the same views for
Models 252 and 400. For the commands above, open `$work/july-results`
or `$work/march-results`. For the Docker menu, open the host directory
you mounted at `/results`.

### Compare discharge at the two gages

Open **`discharge.html`** in a browser to see the simulated hydrographs,
weekly means, peak magnitudes and peak times at Oxford and Coralville.
Move over the curves or use the slider and arrow keys to inspect any
hour. You can share this file on its own. It works offline without Docker.

### Explore the map

From a terminal in the results directory on the host, run

```bash
bash visualize.sh
```

This starts the [NGIAB visualizer](https://github.com/CIROH-UA/ngiab-client)
in a temporary Docker container. Docker downloads the pinned Tethys image
on first use. Map tiles need internet access.

1. Open [Clear Creek](http://127.0.0.1:8080/?model_run_id=Clear-Creek).
   If port 8080 is busy, run `bash visualize.sh 8081` and open the printed address.
2. Select `land_surface_water__runoff_depth` and press **Play**.
   Switch to `water_potential_evaporation_flux` for PET. The map shows
   the 34 hydrofabric divides and their reaches. Individual hillslope
   states remain internal to the model.
3. Search for `cat-1091166` (Oxford) or `cat-1091169` (Coralville).
   Choose t-route **flow** for simulated discharge in m³/s.
4. Press **Ctrl+C** in the terminal to stop the viewer. The results stay on disk.

Keep `config/`, `ngen/` and `troute/` alongside `visualize.sh` when
moving or sharing the map. For older Docker runs, see
[how to add the views without rerunning the model](../../docker/README.md#add-the-views-to-an-earlier-run).

### Inspect the data files

Open `gages.csv` in the chosen output directory. It lists each hourly
interval end in UTC and simulated discharge in m³/s at Oxford
(`wb-1091166`) and Coralville (`wb-1091169`). See the results for
[July](model252/README.md) and [March](model400/README.md).

The `troute/` NetCDF file contains 168 hours of discharge for all 34
reaches. The `ngen/` directory contains divide and nexus CSV files.
This version of NextGen also updates the land models at the end time,
so the divide files and `rain.npy` contain 169 updates.

## Experimental state feedback

Run either command from the repository root with Docker on Linux x86-64.
The [launcher](feedback.sh) uses the existing `rdmolina/hlm-ng:cb06904`
image for NextGen, PET and the warmed Clear Creek cases. It mounts the
current Python sources read-only and uses SciPy. The published image alone
predates state feedback.

```sh
examples/clear-creek/feedback.sh model252
examples/clear-creek/feedback.sh model400
```

NextGen runs a separate [analysis module](feedback.py) before HLM. It reads
the previous forecast of topsoil storage (Model 252) or snow water equivalent
(Model 400). After one hour it moves every other hillslope halfway toward
a synthetic 45 mm observation. After two hours the target is 5 mm. At all
other times it sends zero increments. For example, the first hillslope in
`cat-1091172` shows the following changes in Model 252.

```text
cat-1091172 topsoil[0] at hour 1: forecast 28.060 mm, increment +8.470 mm
cat-1091172 topsoil[0] at hour 2: forecast 36.324 mm, increment -15.662 mm
cat-1091172 topsoil[0] at hour 3: forecast 20.551 mm, increment +0.000 mm
```

The first correction gives 36.530 mm. HLM integrates for another hour
before the analysis module sees 36.324 mm. Both the HLM interval check and
NextGen's cumulative check run every hour in all 34 divides.

This short demonstration uses zero precipitation and, for Model 400, a
constant air temperature of 3 °C. It skips t-route and discards the case
when the container exits. See the [standalone example](../assimilation.py)
to inspect the separate totals for water added and removed.
