# Clear Creek, Iowa

Run Model 252 in NextGen for 12–19 July 2021, starting and ending at
00:00 UTC. The week includes the 15 July peaks at Oxford and Coralville.
The prepared case includes initial states for 1,653 hillslope–link pairs
and 34 t-route reaches. You can start directly on 12 July.

## Run the example

Use a Linux host with Docker, an existing NGIAB image matching the digest
in [run.sh](run.sh), and a local installation of the NOAA NextGen Forcings
Engine. The prepared case and the NOAA environment are stored outside Git.
The launcher uses local files and does not download data or build an image.

From the root of this repository, set `root` to the directory containing
`july-2021/` and `noaa/`. Choose a new output directory for each run.

```bash
root=/path/to/hlm-ng-domain

./examples/clear-creek/run.sh \
    "$root/july-2021" \
    "$root/my-first-run"
```

The default run uses the patched NOAA PET library supplied with the case.
If you need to build it, see the [PET build and test instructions](pet/README.md).
For a compatibility test with the library bundled in NGIAB, pass
`--bundled-pet` before the two directories. That version has known PET
calculation errors. Use a different output directory for each mode.

The launcher looks for the NOAA Python environment in `$root/noaa/engine`
and the BMI source in `$root/noaa/NextGen_Forcings_Engine_BMI`. If they
are elsewhere, set `NOAA_ENV` and `NOAA_BMI` to those directories before
running the command.

## Run in a temporary directory

You can leave all inputs in place. The launcher reads the case and local
package sources through read-only mounts. Only the output directory needs
to be new. With `root` set as above, run the following from the repository root.

```bash
work=$(mktemp -d /tmp/clear-creek.XXXXXXXX)
echo "$work"
./examples/clear-creek/run.sh "$root/july-2021" "$work/results"
```

To follow the simulated hour in a second terminal, set `work` to the printed
path and run `tail -f "$work/results/forcing.log"`. The results are in
`$work/results/gages.csv`. Copy anything you want to keep out of `/tmp`.

If you plan to edit inputs, make a private copy first. Use this alternative
with a fresh directory. The symlink lets the launcher reuse the NOAA
installation, so the original drive must stay mounted.

```bash
work=$(mktemp -d /tmp/clear-creek.XXXXXXXX)
echo "$work"
cp -r "$root/july-2021" "$work/july-2021"
ln -s "$root/noaa" "$work/noaa"
./examples/clear-creek/run.sh "$work/july-2021" "$work/results"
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

Start with `my-first-run/gages.csv`. It contains the hourly interval end
in UTC and simulated discharge in m³/s at Oxford (`wb-1091166`) and
Coralville (`wb-1091169`). The launcher also prints each peak and its time.

The `troute/` NetCDF file contains 168 hours of discharge for all 34
reaches. The `ngen/` directory contains divide and nexus CSV files.
This version of NextGen also updates the land models at the end time,
so the divide files and `rain.npy` contain 169 updates.
