#!/usr/bin/env bash

# Run the complete GloFAS correction workflow in sequence.
# Usage: bash scripts/glofas_correction.sh YYYYMMDD
# Example: bash scripts/glofas_correction.sh 20260722

set -Eeuo pipefail

# Override when needed, for example:
# PYTHON_BIN=/path/to/python bash scripts/glofas_correction.sh 20260722
PYTHON_BIN="${PYTHON_BIN:-python3}"

# -----------------------------------------------------------------------------
# Input validation
# -----------------------------------------------------------------------------
if [[ $# -ne 1 ]]; then
    echo "Usage: bash $(basename "$0") YYYYMMDD" >&2
    echo "Example: bash $(basename "$0") 20260722" >&2
    exit 1
fi

FORECAST_DATE="$1"

if [[ ! "$FORECAST_DATE" =~ ^[0-9]{8}$ ]]; then
    echo "[ERROR] Date must be in YYYYMMDD format: $FORECAST_DATE" >&2
    exit 1
fi

# Validate that the supplied value is an actual calendar date.
"$PYTHON_BIN" - "$FORECAST_DATE" <<'PY'
import sys
from datetime import datetime

value = sys.argv[1]
try:
    datetime.strptime(value, "%Y%m%d")
except ValueError:
    print(f"[ERROR] Invalid calendar date: {value}", file=sys.stderr)
    raise SystemExit(1)
PY

# -----------------------------------------------------------------------------
# Configuration
# -----------------------------------------------------------------------------
# Resolve the repository root so the workflow can run from any clone path.
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
cd "$REPO_ROOT"

SCRIPTS=(
    "scripts/download_glofas.py"
    "scripts/extract_glofas.py"
    "scripts/update_wl.py"
    "scripts/ecorr_blending_glofas.py"
    "scripts/plot_corrected_glofas.py"
    "scripts/plot_raw_glofas.py"
    "scripts/plot_forecast_climatology.py"
)

# -----------------------------------------------------------------------------
# Error reporting
# -----------------------------------------------------------------------------
CURRENT_STEP="initialization"
trap 'status=$?; echo; echo "[FAILED] Step: ${CURRENT_STEP}" >&2; echo "[FAILED] Exit code: ${status}" >&2; exit "${status}"' ERR

# -----------------------------------------------------------------------------
# Pre-run checks
# -----------------------------------------------------------------------------
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
    echo "[ERROR] Python executable not found: $PYTHON_BIN" >&2
    exit 1
fi

for script in "${SCRIPTS[@]}"; do
    if [[ ! -f "$script" ]]; then
        echo "[ERROR] Required script not found: $REPO_ROOT/$script" >&2
        exit 1
    fi
done

# -----------------------------------------------------------------------------
# Run workflow
# -----------------------------------------------------------------------------
START_TIME=$(date +%s)

echo "======================================================================"
echo " GloFAS correction workflow"
echo " Forecast date : $FORECAST_DATE"
echo " Repository    : $REPO_ROOT"
echo " Python        : $PYTHON_BIN"
echo "======================================================================"

TOTAL_STEPS=${#SCRIPTS[@]}
STEP_NUMBER=0

for script in "${SCRIPTS[@]}"; do
    STEP_NUMBER=$((STEP_NUMBER + 1))
    CURRENT_STEP="$script"

    echo
    echo "----------------------------------------------------------------------"
    echo "[STEP $STEP_NUMBER/$TOTAL_STEPS] Running: $script $FORECAST_DATE"
    echo "----------------------------------------------------------------------"

    "$PYTHON_BIN" "$script" "$FORECAST_DATE"

    echo "[DONE] $script"
done

CURRENT_STEP="completed"
END_TIME=$(date +%s)
ELAPSED=$((END_TIME - START_TIME))

printf '\n======================================================================\n'
printf '[SUCCESS] All GloFAS processing steps completed.\n'
printf '[SUCCESS] Forecast date: %s\n' "$FORECAST_DATE"
printf '[SUCCESS] Elapsed time: %02d:%02d:%02d\n' \
    $((ELAPSED / 3600)) $(((ELAPSED % 3600) / 60)) $((ELAPSED % 60))
printf '======================================================================\n'
