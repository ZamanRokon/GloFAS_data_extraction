# Technical Manual: GloFAS Bias-Correction Workflow

## 1. Purpose

This workflow prepares station-level river-discharge forecasts from GloFAS and corrects them using observed water-level data. The corrected outputs support operational review of discharge forecasts at selected Bangladesh river stations.

The pipeline produces:

- raw station ensemble CSVs from GloFAS NetCDF forecasts;
- updated observed water-level CSVs;
- bias-corrected station ensemble CSVs;
- raw and corrected ensemble plots with danger-level discharge reference lines.

## 2. Inputs

### 2.1 Forecast Date

Every run is keyed by a forecast issue date in `YYYYMMDD` format, for example:

```text
20260810
```

### 2.2 GloFAS Forecast Data

`scripts/download_glofas.py` retrieves data from the `cems-glofas-forecast` CDS dataset:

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

### 2.3 Station Coordinates

`scripts/extract_glofas.py` extracts the nearest GloFAS grid cell for these stations:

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

### 2.5 Rating Curves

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

## 4. Setup

Create and activate a Python environment from the repository root:

```bash
python -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

Configure Copernicus CDS credentials in `~/.cdsapirc`. Keep this file outside the repository.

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

## 7. Version-Control Policy

Track:

- source scripts;
- `requirements.txt`;
- documentation;
- `wl_data/` observed station CSVs;
- `rc_curve/` rating-curve model artifacts.

Do not track:

- downloaded NetCDF files;
- extracted raw/corrected forecast CSV outputs;
- generated plots;
- local credentials such as `.env` or `.cdsapirc`.

## 8. Troubleshooting

### CDS authentication fails

Check that `~/.cdsapirc` exists and contains a valid CDS API URL and key.

### BWDB or FFWC requests fail

Some endpoints may require an internal request key. Set `FFWC_INTERNAL_KEY` in `.env`, export it in the shell, and rerun `scripts/update_wl.py`.

### ML rating curve files are missing

Confirm that these files exist:

```text
rc_curve/sheola_model.joblib
rc_curve/sheola_scaler.joblib
rc_curve/sunamganj_model.joblib
rc_curve/sunamganj_scaler.joblib
```
