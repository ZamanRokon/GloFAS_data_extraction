# GloFAS Bias-Correction Workflow

This repository processes GloFAS monthly river-discharge forecasts for some hydrological stations at Bangladesh (Any other points can be added). It downloads control (cf) and probabilistic (pf) forecasts, extracts station time series, updates observed water-level records, converts observed water level to discharge, applies a day-1 bias correction to the ensemble, and creates raw and corrected forecast plots plus two final plots per station (forecast vs historical discharge, and last 15 days observed + forecast).

## Repository Layout

- `scripts/` - all executable workflow scripts.
- `scripts/download_glofas.py` - downloads GloFAS control forecast (CF) and ensemble perturbed forecast (PF) NetCDF files from the CEMS Early Warning Data Store (EWDS). If that fails it falls back to the Open-Meteo Flood API automatically.
- `scripts/fetch_glofas_openmeteo.py` - fallback source: fetches the GloFAS 51-member forecast for each station from the Open-Meteo Flood API and writes the raw station CSVs directly.
- `scripts/glofas_stations.py` - station coordinates shared by the extraction and fallback scripts.
- `scripts/extract_glofas.py` - extracts 51-member station discharge forecasts from the NetCDF files into CSV (skipped automatically when the Open-Meteo fallback already wrote the CSVs).
- `scripts/update_wl.py` - updates observed water-level CSVs from BWDB and FFWC sources.
- `scripts/ecorr_blending_glofas.py` - applies the WL-to-discharge rating-curve correction.
- `scripts/plot_raw_glofas.py` - plots raw station ensembles and danger-level discharge lines where available.
- `scripts/plot_corrected_glofas.py` - plots corrected station ensembles and danger-level discharge lines.
- `scripts/plot_forecast_climatology.py` - final plots per station: (1) corrected forecast against the historical normal range and median, (2) last 15 days of observed discharge followed by the forecast. Danger level is shown only for May-October dates.
- `scripts/glofas_correction.sh` - runs the complete workflow in sequence.
- `wl_data/` - observed water-level history by station.
- `csv_file/obs_discharge.xlsx` - historical observed daily discharge, one sheet per station (`Date`, discharge in m³/s). Kept local only (git-ignored); if it is absent, all history is derived from `wl_data/` through the rating curves.
- `csv_file/hist_discharge/` - merged daily discharge history written by the final plotting step (`source` column: `obs_xlsx` or `wl_rating_curve`).
- `rc_curve/` - trained rating-curve model and scaler artifacts for ML-based stations.
- `docs/TECHNICAL_MANUAL.md` - technical methodology and operating procedure.

Generated NetCDF files, extracted forecast CSVs, and plots are intentionally ignored by git because they are reproducible workflow outputs.

## Quick Start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Configure your ECMWF API key in `~/.cdsapirc` (or the `CDSAPI_KEY` environment variable). `scripts/download_glofas.py` always connects to the CEMS Early Warning Data Store (`https://ewds.climate.copernicus.eu/api`), where GloFAS is hosted, whatever URL `~/.cdsapirc` contains, so the same file can point at CDS or ECDS for other work. Accept the GloFAS forecast licence once on the EWDS dataset page before the first download.

### Forecast data sources

| Source | When used | Notes |
| --- | --- | --- |
| EWDS (`cems-glofas-forecast`) | First choice | Official CEMS distribution; any past issue date; nearest grid cell per station. |
| Open-Meteo Flood API | Automatically if EWDS fails | Free, no key; GloFAS v4, 0.05°, 30 days, 50 members + control. Serves the **latest run only**, so use it for today's or yesterday's issue date. Picks the largest river within ~5 km of the station, which can differ from the EWDS grid cell. Final plots are labelled "GloFAS via Open-Meteo". |

Re-running a date reuses what is already on disk: valid NetCDF files are not downloaded again, and station CSVs that are newer than the NetCDF files are not extracted again (the same goes for a complete set of Open-Meteo CSVs). Set `GLOFAS_FORCE=1` to download and extract again:

```bash
GLOFAS_FORCE=1 bash scripts/glofas_correction.sh 20261207
```

Force a source with `GLOFAS_SOURCE=ewds` or `GLOFAS_SOURCE=openmeteo` (default `auto`), for example:

```bash
GLOFAS_SOURCE=openmeteo bash scripts/glofas_correction.sh 20261207
```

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
python scripts/plot_forecast_climatology.py 20260810
```

Final plots are written to `plots/final/<YYYYMMDD>/`, for example (Bahadurabad, issued 1 Sep 2026):

![Forecast vs historical discharge](docs/images/bahadurabad_20260901_climatology.png)

![Last 15 days observed and forecast](docs/images/bahadurabad_20260901_obs_forecast.png)

Files:

- `<station>_<YYYYMMDD>_climatology.png` - historical normal (25-75 %) band and median, forecast range (10-90 % of the 51 members) and forecast median.
- `<station>_<YYYYMMDD>_obs_forecast.png` - last 15 days observed daily discharge, then forecast range and median, over the same historical normal band and median.

Titles are centred, legends sit to the right of each plot (vertically centred), the historical range stays visible through the semi-transparent forecast band, and the x-axis starts and ends exactly at the first and last plotted dates.
