import warnings
warnings.filterwarnings("ignore")
import pandas as pd
import numpy as np
import os
import sys
import joblib
from datetime import datetime as dt, timedelta as delt
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

# ============================================================================
# Rating Curve Functions
# ============================================================================

# Polynomial rating curves
POLY_STATIONS = {
    "bahadurabad":  [(float('inf'), 0.5012, 3.5061, 4.2019)],
    "amalshid":     [(float('inf'), 1.151,  0.0,    2.68997)],
}

# Exponential rating curve
EXP_STATIONS = {
    "hardinge_bridge": (155.45, 0.4475),
}

def poly_q(wl, rules):
    """Polynomial rating curve Q = c * (WL - a)^n"""
    wl_arr = np.array(wl) if not isinstance(wl, np.ndarray) else wl
    Q = np.zeros_like(wl_arr, dtype=float)
    work = wl_arr.copy()
    for upper_limit, c, a, n in rules:
        mask = work < upper_limit
        if not np.any(mask):
            continue
        Q[mask] = c * np.power(np.maximum(work[mask] - a, 0), n)
        work[mask] = float('inf')
    return Q if isinstance(wl, np.ndarray) else float(Q)

def exp_q(wl, a, b):
    """Exponential rating curve Q = a * exp(b * WL)"""
    wl_arr = np.array(wl) if not isinstance(wl, np.ndarray) else wl
    Q = a * np.exp(b * wl_arr)
    return Q if isinstance(wl, np.ndarray) else float(Q)

def dalia_q(wl):
    """Piecewise polynomial rating curve for dalia"""
    if wl >= 51.0:
        return 6.6847e+01 * (wl - 48.45) ** 2.7979
    else:
        return 5.5531e-03 * (wl - 44.00) ** 5.6958

def ml_q(wl, station_id, date_str, model_dir):
    """ML-based rating curve (WL + year + month)"""
    year = int(date_str[:4])
    month = int(date_str[4:6])
    
    model_path = os.path.join(model_dir, f"{station_id}_model.joblib")
    scaler_path = os.path.join(model_dir, f"{station_id}_scaler.joblib")
    
    if not os.path.exists(model_path) or not os.path.exists(scaler_path):
        raise ValueError(f"ML model not found for {station_id}")
    
    model = joblib.load(model_path)
    scaler = joblib.load(scaler_path)
    
    X_input = np.array([[wl, year, month]])
    X_scaled = scaler.transform(X_input)
    Q = float(model.predict(X_scaled)[0])
    
    return Q

def qbyRC(wl, station_id, date_str, model_dir=""):
    """Convert WL -> Q using appropriate rating curve"""
    if station_id == "dalia":
        return dalia_q(wl)
    elif station_id in POLY_STATIONS:
        return poly_q(wl, POLY_STATIONS[station_id])
    elif station_id in EXP_STATIONS:
        a, b = EXP_STATIONS[station_id]
        return exp_q(wl, a, b)
    elif station_id in ["sheola", "sunamganj"]:
        return ml_q(wl, station_id, date_str, model_dir)
    else:
        raise ValueError(f"No rating curve for station '{station_id}'")

# ============================================================================
# GloFAS Bias Correction with Day-1 Constraint
# ============================================================================
NUM_ENS = 51
MAX_OBS_AGE_DAYS = 3     # oldest day-1 observation accepted, in days before the issue date
OBS_TIME = "06:00:00"    # daily observation time (BD) used for day 1

def correct_station(date_str, station_id, raw_dir, out_dir, wl_dir, model_dir=""):
    """
    Correct GloFAS ensemble discharge using observed WL → discharge bias.
    
    Workflow:
    1. Load raw GloFAS forecast (discharge en_00 to en_50)
    2. Load observed WL data
    3. Take the 06:00 WL on the issue date (or the latest earlier 06:00
       reading, at most MAX_OBS_AGE_DAYS before it)
    4. Convert it to discharge via the rating curve
    5. Calculate bias = obs_Q - ensemble_mean_Q
    6. Set ALL 51 members on day 1 = obs_Q
    7. Apply bias to all future days (day 2 onwards)
    8. Save corrected forecast
    """
    print(f"\n{'='*70}")
    print(f"[INFO] Processing: {station_id} | Forecast date: {date_str}")
    print(f"{'='*70}")
    
    # Build file paths
    raw_file = os.path.join(raw_dir, f"GloFAS_{station_id}_{date_str}.csv")
    out_file = os.path.join(out_dir, f"Corr_GloFAS_{station_id}_{date_str}.csv")
    wl_file = os.path.join(wl_dir, f"{station_id}.csv")
    
    os.makedirs(out_dir, exist_ok=True)
    
    # Validate inputs
    if not os.path.exists(raw_file):
        print(f"[ERROR] Raw forecast not found: {raw_file}")
        return False
    if not os.path.exists(wl_file):
        print(f"[ERROR] Observed WL file not found: {wl_file}")
        return False
    
    # Load raw GloFAS forecast (discharge already in m³/s)
    print(f"[LOAD] Reading raw forecast: {raw_file}")
    all_ens = pd.read_csv(raw_file)
    all_ens['date'] = pd.to_datetime(all_ens['date'])
    all_ens.set_index("date", inplace=True)
    print(f"[INFO] Loaded {len(all_ens)} forecast dates")
    print(f"[INFO] Forecast range: {all_ens.index[0].date()} to {all_ens.index[-1].date()}")
    
    # Load observed WL data
    print(f"[LOAD] Reading observed WL: {wl_file}")

    # Detect comma/tab delimiter and whether the file has a header.
    preview = pd.read_csv(wl_file, sep=None, engine="python", nrows=5)
    normalized_cols = {str(col).strip().lower(): col for col in preview.columns}

    date_key = next(
        (key for key in ("timestamp", "date", "datetime", "time") if key in normalized_cols),
        None
    )
    wl_key = next(
        (key for key in ("wl", "water_level", "water level", "waterlevel") if key in normalized_cols),
        None
    )

    if date_key is not None and wl_key is not None:
        # Headered file, e.g. Date,WL
        wl_df = pd.read_csv(wl_file, sep=None, engine="python")
        wl_df = wl_df.rename(columns={
            normalized_cols[date_key]: "timestamp",
            normalized_cols[wl_key]: "WL"
        })
        wl_df = wl_df[["timestamp", "WL"]]
    else:
        # Headerless two-column file; supports comma or tab delimiters.
        wl_df = pd.read_csv(
            wl_file,
            sep=None,
            engine="python",
            header=None,
            names=["timestamp", "WL"],
            usecols=[0, 1]
        )

    wl_df["timestamp"] = pd.to_datetime(
        wl_df["timestamp"], utc=True, errors="coerce"
    ).dt.tz_localize(None)
    wl_df["WL"] = pd.to_numeric(wl_df["WL"], errors="coerce")

    invalid_rows = wl_df[["timestamp", "WL"]].isna().any(axis=1).sum()
    if invalid_rows:
        print(f"[WARN] Dropping {invalid_rows} invalid WL row(s)")

    wl_df = (
        wl_df.dropna(subset=["timestamp", "WL"])
             .sort_values("timestamp")
             .reset_index(drop=True)
    )

    if wl_df.empty:
        print(f"[ERROR] No valid observed WL records found in {wl_file}")
        return False

    print(f"[INFO] Loaded {len(wl_df)} valid WL observations")
    
    # Observed discharge on the forecast issue date (day 1 of the forecast):
    # the OBS_TIME (06:00 BD) water level of that day through the rating curve.
    # The final plots use the same 06:00 value for each observed day, so
    # corrected day 1 and the observed line meet exactly.
    # If the issue date has no 06:00 reading, the latest earlier 06:00 reading
    # within MAX_OBS_AGE_DAYS is used instead (with a warning).
    issue_date = dt.strptime(date_str, "%Y%m%d").date()
    t06 = wl_df[wl_df["timestamp"].dt.strftime("%H:%M:%S") == OBS_TIME]
    t06 = t06[t06["timestamp"].dt.date <= issue_date]
    if t06.empty:
        print(f"[ERROR] No {OBS_TIME} WL observation on or before {issue_date}")
        return False

    latest = t06.iloc[-1]
    obs_date = latest["timestamp"].date()
    obs_wl = float(latest["WL"])
    age = (issue_date - obs_date).days
    if age > MAX_OBS_AGE_DAYS:
        print(f"[ERROR] Latest {OBS_TIME} WL is from {obs_date}, {age} days before the issue date "
              f"(limit {MAX_OBS_AGE_DAYS}). Update wl_data/{station_id}.csv; station not corrected.")
        return False
    if age > 0:
        print(f"[WARN] No {OBS_TIME} WL on {issue_date}; using {obs_date} ({age} day(s) earlier)")

    try:
        obs_q = float(qbyRC(obs_wl, station_id, date_str, model_dir))
    except Exception as e:
        print(f"[ERROR] Rating curve failed: {e}")
        return False
    print(f"[DEBUG] Observed {latest['timestamp']}: WL = {obs_wl:.2f} m -> Q = {obs_q:.2f} m³/s")

    # Forecast row for the issue date (day 1)
    if issue_date not in all_ens.index.date:
        print(f"[ERROR] Forecast has no row for the issue date {issue_date}")
        return False

    ens_cols = [f"en_{e:02d}" for e in range(0, NUM_ENS)]
    forecast_row_idx = np.where(all_ens.index.date == issue_date)[0][0]
    forecast_row = all_ens.iloc[forecast_row_idx]

    # Calculate ensemble mean on day 1
    sim_q = float(forecast_row[ens_cols].mean())
    print(f"[DEBUG] Forecast ensemble mean Q (day 1) = {sim_q:.2f} m³/s")
    
    # Calculate bias
    bias = obs_q - sim_q
    print(f"\n[BIAS] Obs Q: {obs_q:.2f} m³/s | Forecast Q: {sim_q:.2f} m³/s | Bias: {bias:+.2f} m³/s")
    
    # Apply correction
    print(f"\n[CORRECT] Applying correction...")
    corrected_ens = all_ens.copy()
    
    # Day 1: set all members to observed Q
    print(f"  → Day 1 ({issue_date}): set all 51 members = {obs_q:.2f} m³/s")
    corrected_ens.iloc[forecast_row_idx, corrected_ens.columns.get_indexer(ens_cols)] = obs_q
    
    # Days 2+: apply bias
    if len(all_ens) > 1:
        print(f"  → Days 2-{len(all_ens)}: apply bias {bias:+.2f} m³/s to all members")
        for ens in range(0, NUM_ENS):
            col = f"en_{ens:02d}"
            if col in corrected_ens.columns:
                # Apply bias to all rows except day 1
                mask = corrected_ens.index.date != issue_date
                corrected_ens.loc[mask, col] = corrected_ens.loc[mask, col] + bias
    
    # Save corrected forecast
    corrected_ens.reset_index().to_csv(out_file, index=False)
    print(f"\n[DONE] Corrected forecast saved: {out_file}")
    
    return True


def main(date_str, station_id="", raw_dir="", out_dir="", wl_dir="", model_dir=""):
    """
    Process single station or all available stations.
    
    Usage:
        python scripts/ecorr_blending_glofas.py 20260722 [station] [raw_dir] [out_dir] [wl_dir] [model_dir]
    """
    # Default repository paths
    if not raw_dir:
        raw_dir = str(REPO_ROOT / "csv_file" / "raw" / date_str)
    if not out_dir:
        out_dir = str(REPO_ROOT / "csv_file" / "corrected" / date_str)
    if not wl_dir:
        wl_dir = str(REPO_ROOT / "wl_data")
    if not model_dir:
        model_dir = str(REPO_ROOT / "rc_curve")
    
    print(f"\n{'#'*70}")
    print(f"# GloFAS Bias Correction (WL→Q blending, Day-1 constraint)")
    print(f"# Forecast Date: {date_str}")
    print(f"# Raw Dir:   {raw_dir}")
    print(f"# Out Dir:   {out_dir}")
    print(f"# WL Dir:    {wl_dir}")
    print(f"# Model Dir: {model_dir}")
    print(f"{'#'*70}")
    
    success_count = 0
    fail_count = 0
    
    stations_to_process = ["amalshid", "bahadurabad", "dalia", "hardinge_bridge", "sheola", "sunamganj"]
    
    if station_id:
        # Single station
        if correct_station(date_str, station_id, raw_dir, out_dir, wl_dir, model_dir):
            success_count += 1
        else:
            fail_count += 1
    else:
        # Process all target stations
        print(f"\n[INFO] Processing {len(stations_to_process)} stations: {', '.join(stations_to_process)}\n")
        
        for sid in stations_to_process:
            if correct_station(date_str, sid, raw_dir, out_dir, wl_dir, model_dir):
                success_count += 1
            else:
                fail_count += 1
    
    print(f"\n{'='*70}")
    print(f"[SUMMARY] Success: {success_count} | Failed: {fail_count}")
    print(f"{'='*70}\n")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python scripts/ecorr_blending_glofas.py YYYYMMDD [station] [raw_dir] [out_dir] [wl_dir] [model_dir]")
        sys.exit(1)
    
    date_str = sys.argv[1]
    station_arg = sys.argv[2] if len(sys.argv) > 2 else ""
    raw_dir_arg = sys.argv[3] if len(sys.argv) > 3 else ""
    out_dir_arg = sys.argv[4] if len(sys.argv) > 4 else ""
    wl_dir_arg = sys.argv[5] if len(sys.argv) > 5 else ""
    model_dir_arg = sys.argv[6] if len(sys.argv) > 6 else ""
    
    main(date_str, station_arg, raw_dir_arg, out_dir_arg, wl_dir_arg, model_dir_arg)
