#!/usr/bin/env python3
"""Download GloFAS control (CF) and perturbed (PF) forecasts for one issue date.

Sources, in order (set GLOFAS_SOURCE to force one):
  1. EWDS  - CEMS Early Warning Data Store, https://ewds.climate.copernicus.eu/api
             Writes nc_file/GloFAS_<date>_cf.nc and _pf.nc; extract_glofas.py
             then makes the station CSVs.
  2. Open-Meteo Flood API - used automatically when the EWDS download fails.
             Writes the station CSVs in csv_file/raw/<date>/ directly
             (see fetch_glofas_openmeteo.py), and extract_glofas.py skips.

GLOFAS_SOURCE = auto (default) | ewds | openmeteo

Files that already exist are reused, so a re-run for the same date skips the
download: valid NetCDF files in nc_file/ (EWDS), or a complete set of station
CSVs from an earlier Open-Meteo fetch when EWDS still fails. Set GLOFAS_FORCE=1
to download again.

The EWDS URL is fixed here so ~/.cdsapirc can keep pointing at another data
store (CDS, ECDS, ...) for other work. The API key is read from
GLOFAS_EWDS_KEY, CDSAPI_KEY or ~/.cdsapirc.

Usage: python scripts/download_glofas.py YYYYMMDD
"""

import os
import shutil
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
EWDS_URL = os.environ.get("GLOFAS_EWDS_URL", "https://ewds.climate.copernicus.eu/api")
AREA = [27, 87, 20, 93]  # N, W, S, E
LEADTIME_HOURS = [str(24 * i) for i in range(1, 31)]  # 24..720 h = 30 days
FORCE = os.environ.get("GLOFAS_FORCE", "").strip().lower() in {"1", "true", "yes"}


def nc_ok(path: Path) -> bool:
    """True if path is a readable GloFAS NetCDF containing dis24."""
    if not path.exists() or path.stat().st_size == 0:
        return False
    try:
        import xarray as xr

        with xr.open_dataset(path) as ds:
            return "dis24" in ds
    except Exception:
        return False


def raw_csvs_complete(date_str: str) -> bool:
    """True if every station CSV for this date is already in csv_file/raw/<date>/."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from glofas_stations import STATIONS

    raw_dir = REPO_ROOT / "csv_file" / "raw" / date_str
    return all((raw_dir / f"GloFAS_{s}_{date_str}.csv").exists() for s in STATIONS)


def _request(product_type: str, date_obj: datetime) -> dict:
    return {
        "system_version": ["operational"],
        "hydrological_model": ["lisflood"],
        "product_type": [product_type],
        "variable": "river_discharge_in_the_last_24_hours",
        "year": [f"{date_obj.year}"],
        "month": [f"{date_obj.month:02d}"],
        "day": [f"{date_obj.day:02d}"],
        "leadtime_hour": LEADTIME_HOURS,
        "data_format": "netcdf",
        "download_format": "zip",
        "area": AREA,
    }


def _retrieve_nc(client, product_type: str, date_obj: datetime, target: Path) -> None:
    """Download one product as a zip and move the NetCDF inside it to target."""
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        zip_path = Path(tmp) / "download.zip"
        client.retrieve("cems-glofas-forecast", _request(product_type, date_obj)).download(str(zip_path))
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(tmp)
        nc_files = sorted(Path(tmp).rglob("*.nc"))
        if not nc_files:
            raise RuntimeError(f"No NetCDF file inside the {product_type} download")
        shutil.move(str(nc_files[0]), target)


def download_ewds(date_str: str) -> None:
    import cdsapi

    date_obj = datetime.strptime(date_str, "%Y%m%d")
    output_dir = REPO_ROOT / "nc_file"
    output_dir.mkdir(parents=True, exist_ok=True)

    jobs = [
        ("CF (control forecast)", "control_forecast", output_dir / f"GloFAS_{date_str}_cf.nc"),
        ("PF (ensemble perturbed forecasts)", "ensemble_perturbed_forecasts",
         output_dir / f"GloFAS_{date_str}_pf.nc"),
    ]
    client = None
    for i, (label, product, target) in enumerate(jobs, start=1):
        if not FORCE and nc_ok(target):
            print(f"[{i}/2] {target.name} already exists and is valid - skipping download")
            continue
        if client is None:
            print(f"Data store: {EWDS_URL}")
            client = cdsapi.Client(url=EWDS_URL, key=os.environ.get("GLOFAS_EWDS_KEY"))
        print(f"\n[{i}/2] Downloading GloFAS {label} for {date_str}...")
        _retrieve_nc(client, product, date_obj, target)
        print(f"✓ {target.name}")

    # A previous Open-Meteo fallback for the same date must not be mistaken for EWDS data.
    marker = REPO_ROOT / "csv_file" / "raw" / date_str / "SOURCE.txt"
    if marker.exists():
        marker.unlink()


def download_openmeteo(date_str: str) -> None:
    marker = REPO_ROOT / "csv_file" / "raw" / date_str / "SOURCE.txt"
    if not FORCE and marker.exists() and raw_csvs_complete(date_str):
        print(f"Open-Meteo station CSVs for {date_str} already exist - skipping fetch")
        return
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import fetch_glofas_openmeteo

    if fetch_glofas_openmeteo.main(date_str) != 0:
        raise RuntimeError("Open-Meteo fallback returned no station data")


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: python scripts/download_glofas.py <YYYYMMDD>")
        sys.exit(1)
    date_str = sys.argv[1]
    try:
        datetime.strptime(date_str, "%Y%m%d")
    except ValueError:
        print("Invalid date format. Use YYYYMMDD (e.g., 20260722)")
        sys.exit(1)

    source = os.environ.get("GLOFAS_SOURCE", "auto").strip().lower()
    if FORCE:
        print("[INFO] GLOFAS_FORCE is set - existing files will be downloaded again")
    if source not in {"auto", "ewds", "openmeteo"}:
        print(f"GLOFAS_SOURCE must be auto, ewds or openmeteo (got '{source}')")
        sys.exit(1)

    if source in {"auto", "ewds"}:
        try:
            download_ewds(date_str)
            print("\n✓ EWDS files ready")
            return
        except Exception as exc:
            print(f"\n[WARN] EWDS download failed: {exc}")
            if source == "ewds":
                sys.exit(1)
            print("[INFO] Falling back to the Open-Meteo Flood API\n")

    try:
        download_openmeteo(date_str)
    except Exception as exc:
        print(f"[ERROR] {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
