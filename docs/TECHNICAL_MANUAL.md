# Technical Manual: GloFAS Bias-Correction Workflow

## 1. Purpose

This workflow prepares station-level river-discharge forecasts from GloFAS and corrects them using observed water-level data. The corrected outputs support operational review of discharge forecasts at selected Bangladesh river stations.

The pipeline produces:

- raw station ensemble CSVs from GloFAS NetCDF forecasts;
- updated observed water-level CSVs;
- bias-corrected station ensemble CSVs;
- raw and corrected ensemble plots with danger-level discharge reference lines;
- final station plots comparing the corrected forecast with historical discharge and with the last 15 days of observations.

## 2. Inputs

### 2.1 Forecast Date

Every run is keyed by a forecast issue date in `YYYYMMDD` format, for example:

```text
20260810
```

### 2.2 GloFAS Forecast Data

`scripts/download_glofas.py` retrieves data from the `cems-glofas-forecast` dataset on the CEMS Early Warning Data Store (EWDS, `https://ewds.climate.copernicus.eu/api`). The URL is fixed in the script (override with `GLOFAS_EWDS_URL`); the API key comes from `GLOFAS_EWDS_KEY`, `CDSAPI_KEY` or `~/.cdsapirc`:

- system version: `operational`
- hydrological model: `lisflood`
- variable: `river_discharge_in_the_last_24_hours`
- product types:
  - `control_forecast`
  - `ensemble_perturbed_forecasts`
- lead times: 24 to 720 hours at daily intervals
- area: north 27, west 87, south 20, east 93
- output format: NetCDF inside ZIP

The download step writes:

```text
nc_file/GloFAS_<YYYYMMDD>_cf.nc
nc_file/GloFAS_<YYYYMMDD>_pf.nc
```

#### Fallback source: Open-Meteo Flood API

If the EWDS download fails for any reason (data store unreachable, dataset or key problem, data not yet published), `scripts/download_glofas.py` calls `scripts/fetch_glofas_openmeteo.py`. It requests `https://flood-api.open-meteo.com/v1/flood` for each station with `daily=river_discharge`, `ensemble=true` and a 30-day window starting on the issue date, and writes `csv_file/raw/<YYYYMMDD>/GloFAS_<station>_<YYYYMMDD>.csv` in the same `date,en_00..en_50` format (`river_discharge` → `en_00`, `river_discharge_memberNN` → `en_NN`). It also writes `csv_file/raw/<YYYYMMDD>/SOURCE.txt`; `scripts/extract_glofas.py` sees this file, skips extraction, and the final plots add "GloFAS via Open-Meteo" to their subtitle.

Limitations of the fallback:

- Open-Meteo serves only its latest GloFAS run. For an issue date more than one day old the values are not the original forecast for that date (the script prints a warning).
- Open-Meteo uses the largest river within about 5 km of the coordinate rather than the nearest grid cell, so values can differ from the EWDS extraction.
- Free use is for non-commercial purposes; the data are under CC BY 4.0.

#### Re-runs and skipping

Download and extraction skip work that is already done for the issue date:

- `download_glofas.py` checks each NetCDF file (CF and PF) separately. If it exists, opens and contains `dis24`, it is not downloaded again; a missing or broken file is downloaded.
- If EWDS fails again and a complete set of Open-Meteo CSVs (with `SOURCE.txt`) already exists for that date, the Open-Meteo fetch is skipped too.
- `extract_glofas.py` skips when every station CSV exists and is newer than both NetCDF files.

Water-level update, bias correction and all plots always run, because they depend on the latest observations. Set `GLOFAS_FORCE=1` to download and extract again regardless.

Choose the source with `GLOFAS_SOURCE`: `auto` (default, EWDS then Open-Meteo), `ewds` (EWDS only, fail if it fails) or `openmeteo` (skip EWDS).

### 2.3 Station Coordinates

Coordinates are defined once in `scripts/glofas_stations.py`. `scripts/extract_glofas.py` extracts the nearest GloFAS grid cell for these stations (the Open-Meteo fallback queries the same coordinates):

| Station | Latitude | Longitude |
| --- | ---: | ---: |
| bahadurabad | 25.125 | 89.670 |
| dalia | 26.124 | 89.079 |
| hardinge_bridge | 24.0679 | 89.0179 |
| bhairab_bazar | 24.022 | 90.981 |
| amalshid | 24.882 | 92.493 |
| sheola | 24.872 | 92.197 |
| markuli | 24.684 | 91.386 |
| chhatak | 25.016 | 91.688 |
| sunamganj | 25.076 | 91.425 |
| goalondo | 23.762 | 89.822 |

### 2.4 Observed Water Level

Observed water-level CSVs live in `wl_data/`. Each file contains timestamped water level (`WL`) records. `scripts/update_wl.py` updates the six correction stations:

- `bahadurabad`
- `hardinge_bridge`
- `dalia`
- `amalshid`
- `sheola`
- `sunamganj`

The script uses BWDB as the primary source and FFWC as a secondary source for missing dates.

### 2.5 Historical Observed Discharge

`csv_file/obs_discharge.xlsx` holds daily observed discharge with one sheet per station (`hardinge_bridge`, `bahadurabad`, `amalshid`, `dalia`, `sheola`, `sunamganj`). Each sheet has two columns: `Date` and discharge (m³/s). Sheets may be empty or incomplete.

For the final plots, any date not in the workbook is filled with daily discharge derived from `wl_data/`: every WL reading on that day is converted to Q with the station rating curve (section 2.6) and the values are averaged. Converting each reading before averaging avoids the bias of putting a daily-mean WL through a non-linear curve. The merged series is saved to `csv_file/hist_discharge/<station>_daily_Q.csv` with a `source` column (`obs_xlsx` or `wl_rating_curve`).

### 2.6 Rating Curves

The correction step converts observed water level to discharge:

- polynomial rating curves: `bahadurabad`, `amalshid`
- exponential rating curve: `hardinge_bridge`
- piecewise polynomial rating curve: `dalia`
- ML rating curves: `sheola`, `sunamganj`, using `rc_curve/*_model.joblib` and `rc_curve/*_scaler.joblib`

## 3. Methodology

### 3.1 Download

For the requested issue date, the workflow downloads both deterministic control forecast and 50-member probabilistic forecast files. The control file provides `en_00`; the probabilistic file provides `en_01` through `en_50`.

### 3.2 Station Extraction

For each configured station, the script finds the nearest latitude and longitude indices in the control forecast grid. It then extracts:

- control forecast: `dis24[:, 0, lat_idx, lon_idx]`
- perturbed forecasts: `dis24[:, :, 0, lat_idx, lon_idx]`

The station CSV format is:

```text
date,en_00,en_01,...,en_50
```

Raw station files are written to:

```text
csv_file/raw/<YYYYMMDD>/GloFAS_<station>_<YYYYMMDD>.csv
```

### 3.3 Water-Level Update

For each correction station, `scripts/update_wl.py` reads the existing CSV, requests newer records from BWDB and FFWC, merges records by timestamp, prefers new records for duplicate timestamps, and sorts the final series by date.

BWDB records are treated as primary. FFWC records fill dates that are absent from BWDB.

### 3.4 Observed WL to Observed Discharge

For each correction station, `scripts/ecorr_blending_glofas.py` finds the latest observation at `06:00:00`, reads its water level, and converts it to discharge (`obs_q`) using the configured rating curve.

### 3.5 Bias Calculation

The script locates the forecast row matching the observation date. It computes the ensemble mean across all 51 members:

```text
sim_q = mean(en_00 ... en_50)
bias = obs_q - sim_q
```

### 3.6 Bias Correction

The corrected ensemble is created as follows:

1. On the observation date, all 51 members are set equal to `obs_q`.
2. On all other forecast dates, the scalar `bias` is added to every ensemble member.

Corrected station files are written to:

```text
csv_file/corrected/<YYYYMMDD>/Corr_GloFAS_<station>_<YYYYMMDD>.csv
```

### 3.7 Plotting

The plotting scripts create ensemble box plots for `en_01` through `en_50`, overlay `en_00` as a line, and add danger-level discharge where a station rating curve is configured.

Outputs are written to:

```text
plots/raw/<YYYYMMDD>/
plots/corrected/<YYYYMMDD>/
```

### 3.8 Final Plots

`scripts/plot_forecast_climatology.py` reads the corrected ensemble and produces two plots per station in `plots/final/<YYYYMMDD>/`.

Forecast summary (both plots): for each date, the 10th, 50th and 90th percentiles of the 51 members (`en_00` to `en_50`). The 10-90 % range is a shaded blue band and the median is a solid blue line.

Plot 1, `<station>_<YYYYMMDD>_climatology.png`: historical statistics for each calendar day, pooled from all years within ±7 days of that day and using only data before the issue date. The 25-75 % historical normal range is a light grey band with thin edges and the historical median is a dashed grey line; history is deliberately kept light so the forecast stays the focus. 29 February is treated as 28 February.

Plot 2, `<station>_<YYYYMMDD>_obs_forecast.png`: observed daily discharge for the 15 days up to the issue date (black line; missing days are left as gaps and counted in the legend), followed by the forecast range and median. The historical normal band and median (same method as plot 1) are drawn across the whole period, observed and forecast. A vertical line marks where observations end and the forecast starts.

Layout (both plots): title centred above the plot; legend to the right of the plot area, vertically centred; x-axis limited to the first and last plotted dates (no empty margin). The forecast band (medium blue, semi-transparent) and the thick dark-blue forecast median carry the visual weight; the historical 25th/75th percentile edges and dashed median are drawn on top of the forecast band so the historical range stays visible where the two overlap.

Danger level: the danger WL is converted to discharge with the station rating curve and drawn as a dashed red line only across plotted dates in May-October. When no plotted date is in May-October the line is omitted and the y-axis is fitted to the data alone; otherwise the y-axis is extended to include the danger level.

A run summary is written to `plots/final/<YYYYMMDD>/summary_<YYYYMMDD>.csv`.

## 4. Setup

Create and activate a Python environment from the repository root:

```bash
python -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

Put your ECMWF API key in `~/.cdsapirc` (or `CDSAPI_KEY`). Keep this file outside the repository. The download script always uses the EWDS URL, so `~/.cdsapirc` may point at CDS or ECDS for other projects. Accept the `cems-glofas-forecast` licence on the EWDS website once before the first download.

Optional BWDB/FFWC internal header:

```bash
cp .env.example .env
set -a
source .env
set +a
```

## 5. Full Operating Procedure

Run all steps:

```bash
bash scripts/glofas_correction.sh <YYYYMMDD>
```

Example:

```bash
bash scripts/glofas_correction.sh 20260810
```

The shell script runs these steps in order:

1. `scripts/download_glofas.py`
2. `scripts/extract_glofas.py`
3. `scripts/update_wl.py`
4. `scripts/ecorr_blending_glofas.py`
5. `scripts/plot_corrected_glofas.py`
6. `scripts/plot_raw_glofas.py`
7. `scripts/plot_forecast_climatology.py`

## 6. Manual Step-by-Step Procedure

### Step 1: Download GloFAS NetCDF files

```bash
python scripts/download_glofas.py <YYYYMMDD>
```

Expected outputs:

```text
nc_file/GloFAS_<YYYYMMDD>_cf.nc
nc_file/GloFAS_<YYYYMMDD>_pf.nc
```

### Step 2: Extract station ensembles

```bash
python scripts/extract_glofas.py <YYYYMMDD>
```

If the station CSVs are already newer than the NetCDF files, this step reports that and exits without re-extracting (use `GLOFAS_FORCE=1` to redo it).

If step 1 used the Open-Meteo fallback, this step prints that the CSVs already exist and exits without error.

Expected output folder:

```text
csv_file/raw/<YYYYMMDD>/
```

### Step 3: Update observed water level

```bash
python scripts/update_wl.py <YYYYMMDD>
```

To update only one station:

```bash
python scripts/update_wl.py <YYYYMMDD> sheola
```

### Step 4: Bias-correct station forecasts

```bash
python scripts/ecorr_blending_glofas.py <YYYYMMDD>
```

To correct one station:

```bash
python scripts/ecorr_blending_glofas.py <YYYYMMDD> sheola
```

### Step 5: Plot corrected forecasts

```bash
python scripts/plot_corrected_glofas.py <YYYYMMDD>
```

### Step 6: Plot raw forecasts

```bash
python scripts/plot_raw_glofas.py <YYYYMMDD>
```

### Step 7: Final plots (forecast vs history, observed + forecast)

```bash
python scripts/plot_forecast_climatology.py <YYYYMMDD>
```

To plot one station:

```bash
python scripts/plot_forecast_climatology.py <YYYYMMDD> sheola
```

Expected output folder:

```text
plots/final/<YYYYMMDD>/
```

## 7. Version-Control Policy

Track:

- source scripts;
- `requirements.txt`;
- documentation;
- `wl_data/` observed station CSVs;
- `rc_curve/` rating-curve model artifacts;
- `docs/images/` example plots used in the README.

Do not track:

- downloaded NetCDF files;
- extracted raw/corrected forecast CSV outputs;
- generated plots and `csv_file/hist_discharge/`;
- `csv_file/obs_discharge.xlsx` (historical observed discharge, kept local; without it the history comes from `wl_data/` only);
- local credentials such as `.env` or `.cdsapirc`.

## 8. Troubleshooting

### EWDS fails but the run continues with "Falling back to the Open-Meteo Flood API"

This is expected behaviour when EWDS cannot deliver. Check the `[WARN] EWDS download failed:` line for the reason, fix it if needed and rerun with `GLOFAS_SOURCE=ewds` to replace the fallback data.

### Download fails: "dataset cems-glofas-forecast not found" (404)

The request went to a data store that does not host GloFAS (for example `https://ecds.ecmwf.int/api` or the Climate Data Store). GloFAS is only on EWDS. The current `scripts/download_glofas.py` always uses `https://ewds.climate.copernicus.eu/api`; check that `GLOFAS_EWDS_URL` is not set to another address.

### Authentication or licence errors

Check that `~/.cdsapirc` (or `CDSAPI_KEY` / `GLOFAS_EWDS_KEY`) holds a valid ECMWF API key, and that the GloFAS forecast licence has been accepted on the EWDS website while logged in with the same account.

### BWDB or FFWC requests fail

Some endpoints may require an internal request key. Set `FFWC_INTERNAL_KEY` in `.env`, export it in the shell, and rerun `scripts/update_wl.py`.

### Final plots show "N days missing" or a short history

The observed line and the historical statistics come from `csv_file/obs_discharge.xlsx` and `wl_data/`. Run `scripts/update_wl.py` first, and check `csv_file/hist_discharge/<station>_daily_Q.csv` to see which dates came from which source.

### ML rating curve files are missing

Confirm that these files exist:

```text
rc_curve/sheola_model.joblib
rc_curve/sheola_scaler.joblib
rc_curve/sunamganj_model.joblib
rc_curve/sunamganj_scaler.joblib
```

The models were saved with scikit-learn 1.6.1; `requirements.txt` pins that version because other versions warn and may predict differently.
