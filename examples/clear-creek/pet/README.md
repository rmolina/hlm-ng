# Penman–Monteith PET for Clear Creek

The [example](../README.md) uses NOAA BMI PET once per hydrofabric divide.
The [case archives](../data/README.md) include PET configurations.
Build the patched library separately, or reuse a tested local build.
The instructions below also cover testing NGIAB with its bundled library.

## Why the example supplies a library

The example pins NGIAB v2.1.0 by image digest in [run.sh](../run.sh).
Its [NextGen revision](https://github.com/CIROH-UA/ngen/tree/aebd1ee3a310794d7ab19ac085298d10e00bc5bd/extern/evapotranspiration)
uses NOAA PET `1eb7bd7`. Two calculations affect this case.

1. The [bundled calculation](https://github.com/NOAA-OWP/evapotranspiration/blob/1eb7bd765f1810419923aad30ae95926089c0aac/include/pet_tools.h#L456-L462)
   includes an extra roughness length factor in the psychrometric constant.
   [NOAA corrected this](https://github.com/NOAA-OWP/evapotranspiration/commit/5a8e549c81a4fd75913545feba255777e2fcdc48).
   We build from [revision 6c410f2](https://github.com/NOAA-OWP/evapotranspiration/tree/6c410f2a8bc843043ad25e13239928031b8c5e64),
   which includes that correction.
2. AORC supplies wind at 10 m every hour. The [wind adjustment](https://github.com/NOAA-OWP/evapotranspiration/blob/6c410f2a8bc843043ad25e13239928031b8c5e64/src/pet.c#L92-L106)
   converts it to 2 m for the current calculation and leaves the configured
   measurement height at 2 m. The next update then treats a fresh 10 m wind
   as a 2 m wind. Our [local patch](restore-height.patch) restores the input
   height before returning from each update. See also [NOAA PR 61](https://github.com/NOAA-OWP/evapotranspiration/pull/61).

The launcher mounts the selected library read-only over the target of
`/dmod/shared_libs/libpetbmi.so` for one run. It leaves the installed image
unchanged. This choice belongs to the Clear Creek example. The HLM packages
accept PET rates through BMI and have no dependency on this library.

## Build the patched library

Use Linux with a C/C++ toolchain, CMake 3.12 or later, Make, curl, tar,
patch and sha256sum. Build for the same architecture and a compatible
C runtime as your NGIAB container. Run these commands from the repository
root with the NOAA environment and source paths set as described in the
[example instructions](../README.md#run-from-the-archived-inputs).

```bash
work=$(mktemp -d /tmp/clear-creek.XXXXXXXX)
example=./examples/clear-creek
"$example/data/unpack.sh" "$work/july-2021"
"$example/pet/build.sh" "$work/pet"
PET_BUILD="$work/pet" "$example/run.sh" "$work/july-2021" "$work/results"
```

[build.sh](build.sh) downloads the pinned NOAA source, verifies its SHA-256
digest, applies the patch and builds the shared library. To work offline,
pass the cached GitHub source tarball as a second argument to the build
command. Use a new build directory each time.

The [BMI test](check.c) supplies identical weather twice, changes the wind,
then restores the original weather. The first two rates and the last rate
must agree. The expected sequence in mm/h is
`0.560243156, 0.560243156, 0.493735791, 0.560243156`.
This tests repeatability and the response to wind. It does not establish
the accuracy of PET against observations.

After the test passes, the script writes `libpetbmi.so` and
`libpetbmi.sha256`. Set `PET_BUILD` only to a trusted build directory.
The launcher verifies the local checksum, which can vary with the compiler.
If `PET_BUILD` is unset, the launcher expects a precompiled library in the
case directory matching the reference checksum in [run.sh](../run.sh).

## Test the bundled library

For a compatibility test, use the same case and a separate output directory.

```bash
./examples/clear-creek/run.sh --bundled-pet "$work/july-2021" "$work/bundled"
```

This flag skips the library mount and ignores `PET_BUILD`. It requires no
local PET binary. The per-divide PET configurations in `july-2021/pet/`
are still required. The launcher records `bundled` or `patched` in
`pet-mode.txt`. Use patched PET for the study configuration.

Both modes completed the July example with the same restarts and rainfall.
The bundled library produced 56.5% more PET over the week. Both simulated
peaks occurred one hour later on 15 July.

| Library | Weekly PET | Oxford peak (UTC) | Coralville peak (UTC) |
| --- | ---: | ---: | ---: |
| Patched | 42.58 mm | 13.79 m³/s at 14:00 | 15.51 m³/s at 18:00 |
| Bundled | 66.66 mm | 8.68 m³/s at 15:00 | 9.33 m³/s at 19:00 |

Weekly PET is the area-weighted mean across 34 hydrofabric divides over
168 hours, excluding the terminal land update. The comparison includes
both the NOAA revision change and the local wind correction. It cannot
separate their effects or establish discharge accuracy against observations.
