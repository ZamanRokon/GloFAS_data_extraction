#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from typing import Optional
import os
import sys
import requests
import pandas as pd
from datetime import datetime, timedelta
from collections import defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

# Station map (BWDB Station ID)
STATIONS = {
    "bahadurabad": "SW46.9L",
    "hardinge_bridge": "SW90",
    "dalia": "SW291.5R",
    "amalshid": "SW172",
    "sheola": "SW173",
    "sunamganj": "SW269",
}

# FFWC API station
FFWC_STATIONS = {
    "bahadurabad": 66,
    "hardinge_bridge": 43,
    "dalia": 80,
    "amalshid": 60,
    "sheola": 61,
    "sunamganj": 65,
}


def stamp(date_str: str, time_str: str) -> str:
    """Format to index: YYYY-MM-DDTHH:MM:SS.000000+0000"""
    return f"{date_str}T{time_str}.000000+0000"


# Primary: BWDB
def build_ffwc_headers() -> dict:
    """Build shared request headers for BWDB/FFWC water-level endpoints."""
    headers = {"User-Agent": "Mozilla/5.0",
                   "x-ffwc-internal-key": "FFWC-Project-2026-Secure-V1",
                   "Referer": "https://ffwc.gov.bd",
                   "Accept": "application/json"
    }

    internal_key = os.getenv("FFWC_INTERNAL_KEY")
    if internal_key:
        headers["x-ffwc-internal-key"] = internal_key

    return headers


def fetch_bwdb(station_id: str, from_year: int, to_year: int, cookie: Optional[str] = None) -> list:
    """
    Returns list in the format returned by BWDB API.
    Endpoint returns JSON; each element typically looks like:
    ["01-Jan-25 06:00:00","5.09"]
    """
    url = "http://www.hydrology.bwdb.gov.bd/hydro/module/surface_water/wl_cont_graph_year_wise.php"
    payload = {"station_id": station_id, "from_year": str(from_year), "to_year": str(to_year)}
    headers = build_ffwc_headers()
    if cookie:
        headers["Cookie"] = cookie

    r = requests.post(url, headers=headers, data=payload, timeout=60)
    if r.status_code != 200:
        raise Exception(f"BWDB HTTP {r.status_code}")

    try:
        data = r.json()
    except Exception:
        raise Exception("BWDB: response is not valid JSON")

    if not isinstance(data, list):
        raise Exception("BWDB: API did not return a list")

    return data

def reduce_bwdb_to_daily_map(items: list) -> dict:
    """
    Convert BWDB list -> { 'YYYY-MM-DDTHH:MM:SS.000000+0000': wl, ... }
    Keeps all available timesteps for each day.
    """
    out = {}

    for row in items:
        try:
            ts, wl = row[0], row[1]
            dt = datetime.strptime(ts, "%d-%b-%y %H:%M:%S")
            d = dt.strftime("%Y-%m-%d")
            t = dt.strftime("%H:%M:%S")
            out[stamp(d, t)] = float(wl)
        except Exception:
            continue

    return out


# Secondary: FFWC
def fetch_ffwc(station_id: int, from_date: str, to_date: str) -> dict:
    """
    Calls the new FFWC API:
    https://api.ffwc.gov.bd/data_load/seven-days-observed-waterlevel-by-station/<station_id>/?format=json
    Returns:
        { 'YYYY-MM-DDTHH:MM:SS.000000+0000': wl }
    Keeps all available timesteps.
    """
    url = f"https://api.ffwc.gov.bd/data_load/seven-days-observed-waterlevel-by-station/{station_id}/?format=json"
    headers = build_ffwc_headers()

    r = requests.get(url, headers=headers, timeout=60)
    if r.status_code != 200:
        raise Exception(f"FFWC HTTP {r.status_code}")

    data = r.json()
    if not isinstance(data, list):
        raise Exception("FFWC response invalid")

    start_d = datetime.strptime(from_date, "%Y-%m-%d").date()
    end_d = datetime.strptime(to_date, "%Y-%m-%d").date()

    out = {}

    for rec in data:
        try:
            dt = datetime.strptime(rec["wl_date"], "%Y-%m-%dT%H:%M:%S%z")
            d = dt.date()
            if d < start_d or d > end_d:
                continue

            d_str = dt.strftime("%Y-%m-%d")
            t_str = dt.strftime("%H:%M:%S")
            wl = float(rec["waterlevel"])
            out[stamp(d_str, t_str)] = wl
        except Exception:
            continue

    return out


# CSV I/O
def read_existing_csv(path: str) -> pd.DataFrame:
    if os.path.exists(path) and os.path.getsize(path) > 0:
        try:
            df = pd.read_csv(path, index_col="Date")
            return df
        except Exception:
            pass
    return pd.DataFrame(columns=["WL"]).rename_axis("Date")

def update_csv(path: str, new_map: dict):
    df_old = read_existing_csv(path)
    df_new = pd.DataFrame.from_dict(new_map, orient="index", columns=["WL"])
    df_new.index.name = "Date"

    # merge, prefer new for same timestamps
    df_comb = df_old.combine_first(df_new)
    df_comb.update(df_new)
    df_comb = df_comb.sort_index()

    os.makedirs(os.path.dirname(path), exist_ok=True)
    df_comb.to_csv(path)


# MAIN
def main():
    if len(sys.argv) < 2:
        print("Usage: python scripts/update_wl.py <yyyymmdd> [station_name] [cookie]")
        sys.exit(1)

    run_str = sys.argv[1]
    station_filter = sys.argv[2] if len(sys.argv) > 2 else ""
    cookie = sys.argv[3] if len(sys.argv) > 3 else None

    try:
        run_date = datetime.strptime(run_str, "%Y%m%d")
    except Exception:
        print("Invalid date format. Use YYYYMMDD.")
        sys.exit(1)

    for name, sid in STATIONS.items():
        if station_filter and name.lower() != station_filter.lower():
            continue

        out_file = str(REPO_ROOT / "wl_data" / f"{name}.csv")
        df_old = read_existing_csv(out_file)

        # last known daily date from existing CSV index
        last_date = None
        if not df_old.empty:
            try:
                last_idx = df_old.index[-1]
                last_date = last_idx[:10]
            except Exception:
                last_date = None

        # Decide year range for BWDB pull
        from_year = 2010
        if last_date:
            try:
                from_year = int(last_date[:4])
            except Exception:
                pass
        to_year = run_date.year

        print(f"⏳ {name} ({sid}): BWDB {from_year}→{to_year}")

        # 1) Pull BWDB and reduce to daily
        bwdb_map = {}
        try:
            bwdb_raw = fetch_bwdb(sid, from_year, to_year, cookie)
            bwdb_map = reduce_bwdb_to_daily_map(bwdb_raw)
        except Exception as e:
            print(f"  ⚠️ BWDB error: {e}")

        # 2) Determine date window for FFWC
        if last_date:
            start_dt = datetime.strptime(last_date, "%Y-%m-%d") + timedelta(days=1)
        else:
            start_dt = datetime(from_year, 1, 1)

        end_dt = run_date
        ffwc_map = {}

        if start_dt <= end_dt:
            fd = start_dt.strftime("%Y-%m-%d")
            td = end_dt.strftime("%Y-%m-%d")

            ffwc_sid = FFWC_STATIONS.get(name)
            if ffwc_sid is None:
                print(f"  ⚠️ FFWC skipped: new API station ID not set for {name}")
            else:
                print(f"⏳ {name} (FFWC new id: {ffwc_sid}): FFWC {fd}→{td}")
                try:
                    ffwc_map = fetch_ffwc(ffwc_sid, fd, td)
                except Exception as e:
                    print(f"  ⚠️ FFWC error: {e}")

        # 3) Merge logic
        # BWDB is primary, FFWC only fills missing dates
        # All timesteps are now kept (06:00, 09:00, 12:00, 15:00, etc.)
        merged = dict(bwdb_map)
        bwdb_dates = {k[:10] for k in merged.keys()}

        for k, v in ffwc_map.items():
            d = k[:10]
            if d not in bwdb_dates:
                merged[k] = v

        # 4) Keep only truly new data if CSV already exists
        if last_date:
            merged = {k: v for k, v in merged.items() if k[:10] > last_date}

        # 5) Save
        if merged:
            update_csv(out_file, merged)
            print(f"✅ {name}: Added/updated {len(merged)} record(s).")
        else:
            print(f"ℹ️ {name}: No new data to add.")

if __name__ == "__main__":
    main()
