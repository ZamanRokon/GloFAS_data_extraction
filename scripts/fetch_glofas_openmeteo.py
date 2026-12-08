#!/usr/bin/env python3
"""Fallback GloFAS source: Open-Meteo Global Flood API.

Writes raw station ensembles in the same format as extract_glofas.py
(date,en_00..en_50) to csv_file/raw/<YYYYMMDD>/GloFAS_<station>_<YYYYMMDD>.csv,
so the rest of the workflow runs unchanged.

Source: https://flood-api.open-meteo.com/v1/flood (GloFAS v4, 0.05 deg,
30-day forecast updated daily, 50 ensemble members; free for non-commercial
use, data under CC BY 4.0, no API key).

Differences from the EWDS download - keep in mind when using this source:
* Open-Meteo serves its latest forecast run only. Asking for an older issue
  date returns values stitched from earlier runs, not that day's forecast,
  so use it for today's / yesterday's issue date.
* Open-Meteo picks the largest river within ~5 km of the coordinate instead
  of the nearest grid cell, so the series can differ from the EWDS extraction
  at the same coordinate.
* Members are mapped as: river_discharge -> en_00, river_discharge_memberNN -> en_NN.
  Any member the API does not return is written as an empty column.

Usage:
    python scripts/fetch_glofas_openmeteo.py YYYYMMDD
"""

from __future__ import annotations

import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

from glofas_stations import STATIONS

REPO_ROOT = Path(__file__).resolve().parents[1]
API_URL = "https://flood-api.open-meteo.com/v1/flood"
FORECAST_DAYS = 30
NUM_ENS = 51
SOURCE_FILE = "SOURCE.txt"


def fetch_station(lat: float, lon: float, start: datetime, retries: int = 3) -> tuple[pd.DataFrame, int]:
    params = {
        "latitude": lat,
        "longitude": lon,
        "daily": "river_discharge",
        "ensemble": "true",
        "start_date": start.strftime("%Y-%m-%d"),
        "end_date": (start + timedelta(days=FORECAST_DAYS - 1)).strftime("%Y-%m-%d"),
    }
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            r = requests.get(API_URL, params=params, timeout=60)
            if r.status_code != 200:
                raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
            daily = r.json().get("daily")
            if not daily or "time" not in daily:
                raise RuntimeError("response has no 'daily' block")
            break
        except Exception as exc:  # network hiccup or bad response
            last_err = exc
            if attempt < retries:
                time.sleep(5 * attempt)
    else:
        raise RuntimeError(f"Open-Meteo request failed: {last_err}")

    out = pd.DataFrame({"date": pd.to_datetime(daily["time"]).strftime("%Y-%m-%d")})
    for i in range(NUM_ENS):
        out[f"en_{i:02d}"] = float("nan")

    if "river_discharge" in daily:
        out["en_00"] = pd.to_numeric(pd.Series(daily["river_discharge"]), errors="coerce")
    for key, values in daily.items():
        m = re.fullmatch(r"river_discharge_member(\d+)", key)
        if m and 1 <= int(m.group(1)) < NUM_ENS:
            out[f"en_{int(m.group(1)):02d}"] = pd.to_numeric(pd.Series(values), errors="coerce")

    n_members = int(out.drop(columns="date").notna().any().sum())
    if n_members == 0:
        raise RuntimeError("no river_discharge values returned")
    return out, n_members


def main(date_str: str) -> int:
    issue = datetime.strptime(date_str, "%Y%m%d")
    out_dir = REPO_ROOT / "csv_file" / "raw" / date_str
    out_dir.mkdir(parents=True, exist_ok=True)

    age = (datetime.now(timezone.utc).date() - issue.date()).days
    print(f"[Open-Meteo] Fetching GloFAS ensemble for issue date {issue:%Y-%m-%d}")
    if age > 1:
        print(f"[WARN] Issue date is {age} days old. Open-Meteo only serves its latest run, "
              "so these values are not the original forecast for that date.")

    failed = 0
    for station, (lat, lon) in STATIONS.items():
        try:
            df, n_members = fetch_station(lat, lon, issue)
            path = out_dir / f"GloFAS_{station}_{date_str}.csv"
            df.to_csv(path, index=False)
            print(f"  ✓ {path.name} ({len(df)} days, {n_members} members)")
        except Exception as exc:
            failed += 1
            print(f"  ✗ {station}: {exc}")

    (out_dir / SOURCE_FILE).write_text(
        f"source: open-meteo\nurl: {API_URL}\nfetched_utc: {datetime.now(timezone.utc):%Y-%m-%d %H:%M}\n"
    )
    print(f"[Open-Meteo] Done: {len(STATIONS) - failed} ok, {failed} failed -> {out_dir}")
    return 0 if failed < len(STATIONS) else 1


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python scripts/fetch_glofas_openmeteo.py YYYYMMDD")
        sys.exit(1)
    sys.exit(main(sys.argv[1]))
