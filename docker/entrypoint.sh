#!/usr/bin/env bash
# Run a prepared case offline. The shared NOAA process serves every divide.
set -euo pipefail

usage() {
    echo "Usage: hlm-ng [menu | model252 | model400 | report | shell | --check]"
    echo "Mount an empty writable directory at /results for a seven-day run."
}

choose() {
    printf '\nHLM-NG examples\n\n'
    echo "1. Clear Creek — Model 252 — Summer rainfall"
    echo "2. Clear Creek — Model 400 — Spring snowmelt"
    echo "3. Open shell"
    echo
    while true; do
        printf 'Choose 1, 2 or 3 > '
        if ! read -r choice; then
            echo "Use docker run -it for the menu or pass model252 or model400." >&2
            exit 2
        fi
        case "$choice" in
            1) command=model252; return ;;
            2) command=model400; return ;;
            3) command=shell; return ;;
        esac
    done
}

NOAA_ENV=/opt/noaa/engine
NOAA_PYTHON=/ngen/.venv/bin/python
NOAA_BMI=/opt/noaa/NextGen_Forcings_Engine_BMI:$NOAA_ENV/lib/python3.11/site-packages
source /example/noaa/runtime.sh

command=$*
# Preserve the original unattended July command and default.
if [[ $command == auto ]]; then
    if [[ -t 0 ]]; then command=menu; else command=model252; fi
fi
if [[ $command == menu ]]; then choose; fi
case "$command" in
    -h|--help) usage; exit 0 ;;
    shell) exec /bin/bash ;;
    report)
        # Add the views to an earlier Docker run without changing its simulation files.
        cd /results
        model=$(cat model.txt)
        case "$model" in model252|model400) ;; *) usage; exit 2 ;; esac
        data=/cases/$model/data
        exec /ngen/.venv/bin/python /example/report.py "$data" "$data"
        ;;
    --check|"clear-creek --check"|"model252 --check"|"model400 --check")
        LD_LIBRARY_PATH=/dmod/shared_libs /opt/pet/check /opt/pet/test-config.txt
        for model in model252 model400; do
            if [[ $command == --check || $command == "$model --check" || ( $command == "clear-creek --check" && $model == model252 ) ]]; then
                echo "Checking $model"
                # Exercise the compiled library and the model callback on one divide.
                HLM_NG_SOLVER=numba "$NOAA_PYTHON" - "$model" <<'PY'
from pathlib import Path
import sys

from hlm_models.model252 import BmiHlm252
from hlm_models.model400 import BmiHlm400

case = sys.argv[1]
bmi = {"model252": BmiHlm252, "model400": BmiHlm400}[case]()
config = next((Path("/cases") / case / "data/hlm").glob("cat-*.json"))
bmi.initialize(str(config))
for name in bmi.get_input_var_names():
    bmi.get_value_ptr(name).fill(0.0)
bmi.update()
balance = bmi.water_balance
if balance is None or balance.intervals != 1 or balance.violations:
    raise RuntimeError(f"Unexpected interval water balance for {case}: {balance}")
for name in ("in", "out", "stored", "leaked"):
    bmi.get_value_ptr("ngen::mass_" + name)
bmi.finalize()
PY
                "${noaa_python[@]}" /example/forcing.py "/cases/$model/data" --check
            fi
        done
        exit 0 ;;
    clear-creek) command=model252 ;;
    model252|model400) ;;
    *) usage >&2; exit 2 ;;
esac

export CASE_DIR=/cases/$command
cd /results
if [[ ! -w . || -n $(ls -A) ]]; then
    echo "Mount an empty directory at /results writable by UID $(id -u)." >&2
    exit 1
fi
mkdir ngen troute
echo patched >pet-mode.txt
echo "$command" >model.txt
start_rain /example "$CASE_DIR/data"
/bin/bash /example/nextgen.sh 2>&1 | tee ngen.log
finish_rain /example
/ngen/.venv/bin/python /example/report.py "$CASE_DIR/data" "$CASE_DIR/data"
