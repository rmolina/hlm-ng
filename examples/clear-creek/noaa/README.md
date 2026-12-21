# NOAA forcing for Clear Creek

The [Clear Creek example](../README.md) runs one NOAA NextGen Forcings
Engine. It reads the archived AORC grids and interpolates
precipitation to the centers of 38,242 mesh triangles. The example
weights the triangles by area within each hillslope and converts mm/s to
m/s. All 34 divides share one hourly field. Model 400 also receives
air temperature on the same mesh, converted from kelvin to °C.

The [Docker image](../../../docker/README.md) runs NOAA using NGIAB's
Python with extra dependencies private to the forcing process. If you use
that image, skip the host installation below. The host launcher uses a
separate NOAA environment alongside an existing NGIAB image.

## Install on Linux x86-64

First [unpack the case](../README.md#prepare-the-inputs) to define
`example` and `work`. Use a new directory for the installation. With
[micromamba](https://mamba.readthedocs.io/en/latest/installation/micromamba-installation.html)
on your PATH, run

```bash
"$example/noaa/install.sh" "$work/noaa"
```

The [installer](install.sh) downloads the [NOAA source at 5c17ceb](https://github.com/NOAA-OWP/ngen-forcing/tree/5c17ceb95babc72d95fdf2c2516eaece6d189d75/NextGen_Forcings_Engine_BMI),
checks its SHA-256 digest and extracts the unmodified Python package.
The [explicit package list](linux-64.txt) pins conda-forge builds and
SHA-256 hashes. A fresh installation downloads about 240 MB in total.
The engine and cached packages may share files on the same filesystem.
No shell activation or system Python packages are needed.

We tested micromamba 2.3.0, Python 3.11.18, ESMF and ESMPy 8.7.0
with MPICH, NumPy 1.26.4 and pandas 2.3.3. The NOAA revision relies on
an ESMPy version helper and on pandas clock behavior. The launcher sets
`ESMFMKFILE` for this environment. The archived NetCDF inputs need no
GRIB conversion.

## Verify two hours

```bash
"$example/model252/run.sh" --check-noaa "$work/july-2021"
```

This runs the same mesh and rainfall code as the full simulation in a
temporary directory. It checks triangle coordinates, area weights, units,
the order of hillslope IDs in every divide and both UTC timestamps.
At 00:00 on 12 July 2021, 245 hillslopes receive rain. The check compares
the mean and maximum rates against the original weekly run. At 01:00 all
1,653 rates are zero. Use the unedited example data for these checks.

The expected final line is

```text
NOAA check passed for 38,242 triangles, 1,653 hillslopes and 34 divides.
```

For March run `"$example/model400/run.sh" --check-noaa "$work/march-2021"`.
The first two fields are dry. Their mean hillslope temperatures are
5.69087 and 5.10426 °C. The check tests both values and verifies grid
and time alignment.

ESMPy may warn about `coord_sys` when reading the mesh file, and pandas
may warn about `TimedeltaIndex`. The pinned versions passed both hourly
checks with these warnings. An MPI initialization error can indicate that
the host blocks local sockets. Run the check where MPI can open them.
After the check passes, [build PET and run the week](../README.md#build-pet-and-run).

## Reuse an installation

For several runs, install once in a persistent directory such as
`$HOME/clear-creek-noaa`. Set these variables before checking or running
a case in a different directory.

```bash
export NOAA_ENV="$HOME/clear-creek-noaa/engine"
export NOAA_BMI="$HOME/clear-creek-noaa/NextGen_Forcings_Engine_BMI"
"$example/model252/run.sh" --check-noaa "$work/july-2021"
```

For another installation, point `NOAA_ENV` to the directory containing
`bin/python` and `lib/esmf.mk`, and `NOAA_BMI` to the parent of
`NextGen_Forcings_Engine/`. Use `unset NOAA_ENV NOAA_BMI` to restore
automatic discovery beside the case.

To reuse the downloaded source, pass its `.tar.gz` path as a second
argument to `install.sh`. The same digest check applies. Micromamba
still needs access to any packages missing from its cache.
