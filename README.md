# GloFAS Bias-Correction Workflow

This repository processes daily GloFAS river-discharge forecasts for Bangladesh stations. It downloads control and probabilistic forecasts, extracts station time series, updates observed water-level records, converts observed water level to discharge, applies a day-1 bias correction to the ensemble, and creates raw and corrected forecast plots.

## Repository Layout

- `scripts/` - all executable workflow scripts.
- `scripts/download_glofas.py` - downloads GloFAS control forecast (CF) and ensemble perturbed forecast (PF) NetCDF files from the Copernicus CDS API.
- `scripts/extract_glofas.py` - extracts 51-member station discharge forecasts from the NetCDF files into CSV.
- `scripts/update_wl.py` - updates observed water-level CSVs from BWDB and FFWC sources.
- `scripts/ecorr_blending_glofas.py` - applies the WL-to-discharge rating-curve correction.
- `scripts/plot_raw_glofas.py` - plots raw station ensembles and danger-level discharge lines where available.
- `scripts/plot_corrected_glofas.py` - plots corrected station ensembles and danger-level discharge lines.
- `scripts/glofas_correction.sh` - runs the complete workflow in sequence.
- `wl_data/` - observed water-level history by station.
- `rc_curve/` - trained rating-curve model and scaler artifacts for ML-based stations.
- `docs/TECHNICAL_MANUAL.md` - technical methodology and operating procedure.

Generated NetCDF files, extracted forecast CSVs, and plots are intentionally ignored by git because they are reproducible workflow outputs.

## Quick Start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Configure CDS API access in `~/.cdsapirc` as described by the Copernicus Climate Data Store. If your BWDB/FFWC access requires an internal header, copy `.env.example` to `.env`, set `FFWC_INTERNAL_KEY`, and export it before running.

Run the full workflow for a forecast issue date:

```bash
bash scripts/glofas_correction.sh 20260810
```

Run individual steps:

```bash
python scripts/download_glofas.py 20260810
python scripts/extract_glofas.py 20260810
python scripts/update_wl.py 20260810
python scripts/ecorr_blending_glofas.py 20260810
python scripts/plot_corrected_glofas.py 20260810
python scripts/plot_raw_glofas.py 20260810
```
