import xarray as xr
import pandas as pd
import numpy as np
from pathlib import Path
import sys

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

# Station coordinates
stations = {
    'bahadurabad': (25.125, 89.67),
    'dalia': (26.124, 89.079),
    'hardinge_bridge': (24.0679, 89.0179),
    'bhairab_bazar': (24.022, 90.981),
    'amalshid': (24.882, 92.493),
    'sheola': (24.872, 92.197),
    'markuli': (24.684, 91.386),
    'chhatak': (25.016, 91.688),
    'sunamganj': (25.076, 91.425),
    'goalondo': (23.762, 89.822)
}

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
