import os
from pathlib import Path
import sys

from glofas_stations import STATIONS

REPO_ROOT = Path(__file__).resolve().parents[1]

# Get date from command line
if len(sys.argv) < 2:
    print("Usage: python scripts/extract_glofas.py <YYYYMMDD>")
    print("Example: python scripts/extract_glofas.py 20260722")
    sys.exit(1)

date_str = sys.argv[1]

# File paths
nc_file_cf = REPO_ROOT / "nc_file" / f"GloFAS_{date_str}_cf.nc"
nc_file_pf = REPO_ROOT / "nc_file" / f"GloFAS_{date_str}_pf.nc"
output_dir = REPO_ROOT / "csv_file" / "raw" / date_str

# Create output directory if not exists
Path(output_dir).mkdir(parents=True, exist_ok=True)

# If the NetCDF files are missing but download_glofas.py fell back to the
# Open-Meteo Flood API, the station CSVs are already in output_dir.
source_marker = Path(output_dir) / "SOURCE.txt"
if not (nc_file_cf.exists() and nc_file_pf.exists()):
    if source_marker.exists():
        print("NetCDF files not found; station CSVs were written by the Open-Meteo fallback.")
        print(f"Skipping extraction. Files in: {output_dir}")
        sys.exit(0)
    print(f"[ERROR] Missing {nc_file_cf} or {nc_file_pf}. Run scripts/download_glofas.py first.")
    sys.exit(1)
if source_marker.exists():
    source_marker.unlink()  # EWDS NetCDF wins over an earlier fallback for this date
else:
    # Skip if every station CSV exists and is newer than both NetCDF files.
    force = os.environ.get("GLOFAS_FORCE", "").strip().lower() in {"1", "true", "yes"}
    csvs = [Path(output_dir) / f"GloFAS_{s}_{date_str}.csv" for s in STATIONS]
    nc_time = max(nc_file_cf.stat().st_mtime, nc_file_pf.stat().st_mtime)
    if not force and all(p.exists() and p.stat().st_mtime >= nc_time for p in csvs):
        print(f"Station CSVs for {date_str} already extracted and up to date - skipping")
        print(f"Files in: {output_dir}  (set GLOFAS_FORCE=1 to re-extract)")
        sys.exit(0)

import numpy as np
import pandas as pd
import xarray as xr

# Station coordinates (shared with the Open-Meteo fallback)
stations = STATIONS

# Open NetCDF files
print("Opening CF (control forecast) file...")
ds_cf = xr.open_dataset(nc_file_cf)

print("Opening PF (probabilistic forecast) file...")
ds_pf = xr.open_dataset(nc_file_pf)

# Get forecast reference date from file date string (YYYYMMDD)
ref_date = pd.to_datetime(date_str, format='%Y%m%d')

# Generate 30 daily dates starting from forecast_reference_time
dates = pd.date_range(start=ref_date, periods=len(ds_cf.forecast_period), freq='D').strftime('%Y-%m-%d')

# Extract dis24 data
# CF: shape (forecast_period=30, forecast_reference_time=1, lat=140, lon=120)
dis24_cf = ds_cf['dis24'].values

# PF: shape (number=50, forecast_period=30, forecast_reference_time=1, lat=140, lon=120)
dis24_pf = ds_pf['dis24'].values

# Extract for each station
for station_name, (lat, lon) in stations.items():
    # Find nearest grid indices
    lat_idx = np.argmin(np.abs(ds_cf.latitude.values - lat))
    lon_idx = np.argmin(np.abs(ds_cf.longitude.values - lon))
    
    # Extract control forecast (CF): shape (30,)
    # dis24_cf[:, 0, lat_idx, lon_idx] -> shape (30,)
    data_cf = dis24_cf[:, 0, lat_idx, lon_idx]
    
    # Extract probabilistic forecast (PF): shape (50, 30)
    # dis24_pf[:, :, 0, lat_idx, lon_idx] -> shape (50, 30)
    data_pf = dis24_pf[:, :, 0, lat_idx, lon_idx]
    
    # Create DataFrame
    df_dict = {'date': dates}
    
    # Add en_00 from control forecast
    df_dict['en_00'] = data_cf
    
    # Add en_01 to en_50 from probabilistic forecast
    for ens_idx in range(50):
        col_name = f'en_{ens_idx+1:02d}'
        df_dict[col_name] = data_pf[ens_idx, :]
    
    df = pd.DataFrame(df_dict)
    
    # Save CSV
    csv_filename = f"GloFAS_{station_name}_{date_str}.csv"
    csv_path = Path(output_dir) / csv_filename
    df.to_csv(csv_path, index=False)
    
    print(f"✓ {csv_filename} (grid: lat_idx={lat_idx}, lon_idx={lon_idx})")

print(f"\nAll files saved to: {output_dir}")
ds_cf.close()
ds_pf.close()
