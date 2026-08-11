import cdsapi
import sys
import os
from pathlib import Path
import zipfile
import shutil
from datetime import datetime

REPO_ROOT = Path(__file__).resolve().parents[1]

# Get date from command line
if len(sys.argv) < 2:
    print("Usage: python scripts/download_glofas.py <YYYYMMDD>")
    print("Example: python scripts/download_glofas.py 20260722")
    sys.exit(1)

date_str = sys.argv[1]

# Parse date
try:
    date_obj = datetime.strptime(date_str, '%Y%m%d')
    year = str(date_obj.year)
    month = f"{date_obj.month:02d}"
    day = f"{date_obj.day:02d}"
except ValueError:
    print("Invalid date format. Use YYYYMMDD (e.g., 20260722)")
    sys.exit(1)

# Output directory
output_dir = REPO_ROOT / "nc_file"
Path(output_dir).mkdir(parents=True, exist_ok=True)

# Leadtime hours: 24, 48, 72, ..., 720 (30 days)
leadtime_hours = [str(24 * i) for i in range(1, 31)]

# CDS API client
client = cdsapi.Client()

# ============================================================
# DOWNLOAD CONTROL FORECAST (CF)
# ============================================================
print(f"\n[1/2] Downloading GloFAS CF (control forecast) for {date_str}...")

request_cf = {
    "system_version": ["operational"],
    "hydrological_model": ["lisflood"],
    "product_type": ["control_forecast"],
    "variable": "river_discharge_in_the_last_24_hours",
    "year": [year],
    "month": [month],
    "day": [day],
    "leadtime_hour": leadtime_hours,
    "data_format": "netcdf",
    "download_format": "zip",
    "area": [27, 87, 20, 93]
}

cf_zip = output_dir / f"GloFAS_{date_str}_cf.zip"
cf_request = client.retrieve("cems-glofas-forecast", request_cf)
cf_request.download(str(cf_zip))
print(f"✓ Downloaded CF to {cf_zip}")

# Extract and rename CF
print("Extracting CF file...")
with zipfile.ZipFile(cf_zip, 'r') as zip_ref:
    zip_ref.extractall(output_dir)

# Find and rename the extracted NC file
for file in os.listdir(output_dir):
    if file.endswith('.nc') and 'cf' not in file.lower():
        old_path = os.path.join(output_dir, file)
        new_path = output_dir / f"GloFAS_{date_str}_cf.nc"
        shutil.move(old_path, new_path)
        print(f"✓ Renamed to GloFAS_{date_str}_cf.nc")
        break

# Remove zip
os.remove(cf_zip)

# ============================================================
# DOWNLOAD PROBABILISTIC FORECAST (PF)
# ============================================================
print(f"\n[2/2] Downloading GloFAS PF (ensemble perturbed forecasts) for {date_str}...")

request_pf = {
    "system_version": ["operational"],
    "hydrological_model": ["lisflood"],
    "product_type": ["ensemble_perturbed_forecasts"],
    "variable": "river_discharge_in_the_last_24_hours",
    "year": [year],
    "month": [month],
    "day": [day],
    "leadtime_hour": leadtime_hours,
    "data_format": "netcdf",
    "download_format": "zip",
    "area": [27, 87, 20, 93]
}

pf_zip = output_dir / f"GloFAS_{date_str}_pf.zip"
pf_request = client.retrieve("cems-glofas-forecast", request_pf)
pf_request.download(str(pf_zip))
print(f"✓ Downloaded PF to {pf_zip}")

# Extract and rename PF
print("Extracting PF file...")
with zipfile.ZipFile(pf_zip, 'r') as zip_ref:
    zip_ref.extractall(output_dir)

# Find and rename the extracted NC file
for file in os.listdir(output_dir):
    if file.endswith('.nc') and 'pf' not in file.lower() and 'cf' not in file.lower():
        old_path = os.path.join(output_dir, file)
        new_path = output_dir / f"GloFAS_{date_str}_pf.nc"
        shutil.move(old_path, new_path)
        print(f"✓ Renamed to GloFAS_{date_str}_pf.nc")
        break

# Remove zip
os.remove(pf_zip)

print(f"\n✓ All done!")
print(f"Files saved to: {output_dir}")
print(f"  - GloFAS_{date_str}_cf.nc")
print(f"  - GloFAS_{date_str}_pf.nc")
