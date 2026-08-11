#!/usr/bin/env python3
"""Plot corrected GloFAS ensemble forecasts.

Plot contents
-------------
- en_00: deterministic IFS control forecast (IFS-CF), shown as a line.
- en_01 ... en_50: perturbed forecasts (IFS-PF), shown as one box plot per date.
- Station danger-level discharge: converted from the station danger-level WL
  using the same rating-curve logic used during bias correction.

Usage
-----
Single station:
    python scripts/plot_corrected_glofas.py 20260722 amalshid

All stations available in the corrected directory:
    python scripts/plot_corrected_glofas.py 20260722

Optional directories:
    python scripts/plot_corrected_glofas.py YYYYMMDD [station] [corrected_dir] [plot_dir] [model_dir]
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# Station configuration
# ---------------------------------------------------------------------------
DANGER_WL_M = {
    "sheola": 13.05,
    "sunamganj": 7.80,
    "hardinge bridge": 13.80,
    "amalshid": 15.40,
    "bahadurabad": 19.05,
    "dalia": 52.15,
}

STATION_DISPLAY = {
    "sheola": "Sheola",
    "sunamganj": "Sunamganj",
    "hardinge bridge": "Hardinge Bridge",
    "amalshid": "Amalshid",
    "bahadurabad": "Bahadurabad",
    "dalia": "Dalia",
}

POLY_STATIONS = {
    "bahadurabad": [(float("inf"), 0.5012, 3.5061, 4.2019)],
    "amalshid": [(float("inf"), 1.151, 0.0, 2.68997)],
}

EXP_STATIONS = {
    "hardinge bridge": (155.45, 0.4475),
}

NUM_ENS = 51
PF_COLUMNS = [f"en_{i:02d}" for i in range(1, NUM_ENS)]


def normalize_station(station: str) -> str:
    """Convert common station spellings to the canonical station key."""
    key = station.strip().lower().replace("-", " ").replace("_", " ")
    key = " ".join(key.split())

    aliases = {
        "hardinge": "hardinge bridge",
        "hardinge bridge": "hardinge bridge",
        "bahadurabad": "bahadurabad",
        "amalshid": "amalshid",
        "dalia": "dalia",
        "sheola": "sheola",
        "sunamganj": "sunamganj",
    }
    if key not in aliases:
        raise ValueError(
            f"Unknown station '{station}'. Valid stations: "
            + ", ".join(STATION_DISPLAY.values())
        )
    return aliases[key]


# ---------------------------------------------------------------------------
# Rating curves: WL -> discharge
# ---------------------------------------------------------------------------
def poly_q(wl: float, rules: list[tuple[float, float, float, float]]) -> float:
    for upper_limit, c, a, n in rules:
        if wl < upper_limit:
            return float(c * np.power(max(wl - a, 0.0), n))
    raise ValueError(f"No polynomial rule covers WL={wl}")


def exp_q(wl: float, a: float, b: float) -> float:
    return float(a * np.exp(b * wl))


def dalia_q(wl: float) -> float:
    if wl >= 51.0:
        return float(6.6847e1 * (wl - 48.45) ** 2.7979)
    return float(5.5531e-3 * (wl - 44.00) ** 5.6958)


def ml_q(wl: float, station: str, date_str: str, model_dir: str) -> float:
    """ML rating curve using [WL, year, month]."""
    model_path = Path(model_dir) / f"{station}_model.joblib"
    scaler_path = Path(model_dir) / f"{station}_scaler.joblib"

    missing = [str(p) for p in (model_path, scaler_path) if not p.exists()]
    if missing:
        raise FileNotFoundError(
            f"ML rating-curve file(s) missing for {station}: {', '.join(missing)}"
        )

    model = joblib.load(model_path)
    scaler = joblib.load(scaler_path)

    year = int(date_str[:4])
    month = int(date_str[4:6])
    x_input = np.array([[wl, year, month]], dtype=float)
    x_scaled = scaler.transform(x_input)
    return float(model.predict(x_scaled)[0])


def q_by_rating_curve(wl: float, station: str, date_str: str, model_dir: str) -> float:
    if station == "dalia":
        return dalia_q(wl)
    if station in POLY_STATIONS:
        return poly_q(wl, POLY_STATIONS[station])
    if station in EXP_STATIONS:
        a, b = EXP_STATIONS[station]
        return exp_q(wl, a, b)
    if station in {"sheola", "sunamganj"}:
        return ml_q(wl, station, date_str, model_dir)
    raise ValueError(f"No rating curve configured for '{station}'")


def danger_discharge(station: str, date_str: str, model_dir: str) -> tuple[float, float]:
    danger_wl = DANGER_WL_M[station]
    danger_q = q_by_rating_curve(danger_wl, station, date_str, model_dir)
    return danger_wl, danger_q


# ---------------------------------------------------------------------------
# Input and plotting
# ---------------------------------------------------------------------------
def locate_corrected_csv(corrected_dir: str, station: str, date_str: str) -> Path:
    """Support both space and underscore station filenames."""
    tokens = [station, station.replace(" ", "_")]
    candidates = [
        Path(corrected_dir) / f"Corr_GloFAS_{token}_{date_str}.csv"
        for token in tokens
    ]

    for path in candidates:
        if path.exists():
            return path

    expected = " or ".join(str(p) for p in candidates)
    raise FileNotFoundError(f"Corrected forecast CSV not found: {expected}")


def load_corrected_csv(csv_path: Path) -> pd.DataFrame:
    df = pd.read_csv(csv_path)

    if "date" not in df.columns:
        raise ValueError(f"Missing 'date' column in {csv_path}")

    required = ["en_00", *PF_COLUMNS]
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(
            f"Missing {len(missing)} ensemble column(s) in {csv_path}: "
            + ", ".join(missing[:10])
        )

    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    for col in required:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df = df.dropna(subset=["date"]).sort_values("date").reset_index(drop=True)
    if df.empty:
        raise ValueError(f"No valid forecast dates in {csv_path}")
    if df[required].isna().all(axis=None):
        raise ValueError(f"No valid ensemble discharge values in {csv_path}")

    return df


def plot_station(
    date_str: str,
    station_input: str,
    corrected_dir: str,
    plot_dir: str,
    model_dir: str,
) -> dict[str, object]:
    station = normalize_station(station_input)
    display_name = STATION_DISPLAY[station]

    csv_path = locate_corrected_csv(corrected_dir, station, date_str)
    df = load_corrected_csv(csv_path)
    danger_wl, danger_q = danger_discharge(station, date_str, model_dir)

    output_dir = Path(plot_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    station_token = station.replace(" ", "_")
    output_path = output_dir / f"Corr_GloFAS_{station_token}_{date_str}.png"

    dates = df["date"]
    date_positions = mdates.date2num(dates.to_numpy(dtype="datetime64[ns]"))
    pf_values = [
        row.dropna().to_numpy(dtype=float)
        for _, row in df[PF_COLUMNS].iterrows()
    ]

    fig, ax = plt.subplots(figsize=(15, 7.5))

    # IFS-PF: en_01 to en_50 as daily box plots.
    ax.boxplot(
        pf_values,
        positions=date_positions,
        widths=0.55,
        manage_ticks=False,
        showfliers=False,
    )

    # IFS-CF: en_00 as deterministic line.
    cf_line, = ax.plot(
        dates,
        df["en_00"],
        marker="o",
        markersize=3.5,
        linewidth=1.8,
        label="IFS-CF",
        zorder=3,
    )

    # Dummy legend handle representing the IFS-PF box plots.
    pf_handle, = ax.plot(
        [],
        [],
        marker="s",
        markersize=8,
        fillstyle="none",
        linestyle="None",
        label="IFS-PF",
    )

    danger_line = ax.axhline(
        danger_q,
        linestyle="--",
        color='darkred',
        linewidth=2.0,
        label=(
            f"Danger-level discharge: {danger_q:,.2f} m³/s "
            f"(WL {danger_wl:.2f} m)"
        ),
        zorder=2,
    )

    issue_date = pd.to_datetime(date_str, format="%Y%m%d").strftime("%d %B %Y")
    ax.set_title(
        f"Corrected Ensemble Forecast – {display_name}\n"
        f"Forecast issued: {issue_date}"
    )
    ax.set_xlabel("Forecast date")
    ax.set_ylabel("Discharge (m³/s)")
    ax.grid(True, axis="y", linestyle=":", alpha=0.6)
    ax.set_ylim(bottom=0)

    ax.xaxis_date()
    ax.xaxis.set_major_locator(mdates.AutoDateLocator(minticks=6, maxticks=12))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d-%b"))
    fig.autofmt_xdate(rotation=45, ha="right")

    ax.legend(
        handles=[cf_line, pf_handle, danger_line],
        loc="best",
        frameon=True,
    )

    fig.tight_layout()
    fig.savefig(output_path, dpi=900, bbox_inches="tight")
    plt.close(fig)

    print(f"[DONE] {display_name}")
    print(f"       Corrected CSV: {csv_path}")
    print(f"       Danger WL:     {danger_wl:.2f} m")
    print(f"       Danger Q:      {danger_q:,.2f} m³/s")
    print(f"       Plot:          {output_path}")

    return {
        "station": station,
        "station_name": display_name,
        "danger_wl_m": danger_wl,
        "danger_q_m3s": danger_q,
        "corrected_csv": str(csv_path),
        "plot_file": str(output_path),
        "status": "success",
    }


def main() -> None:
    if len(sys.argv) < 2:
        print(
            "Usage: python scripts/plot_corrected_glofas.py YYYYMMDD "
            "[station] [corrected_dir] [plot_dir] [model_dir]"
        )
        sys.exit(1)

    date_str = sys.argv[1]
    station_arg = sys.argv[2] if len(sys.argv) > 2 else ""
    corrected_dir = (
        sys.argv[3] if len(sys.argv) > 3 else str(REPO_ROOT / "csv_file" / "corrected" / date_str)
    )
    plot_dir = sys.argv[4] if len(sys.argv) > 4 else str(REPO_ROOT / "plots" / "corrected" / date_str)
    model_dir = sys.argv[5] if len(sys.argv) > 5 else str(REPO_ROOT / "rc_curve")

    # Validate date format early.
    pd.to_datetime(date_str, format="%Y%m%d", errors="raise")

    stations = (
        [normalize_station(station_arg)]
        if station_arg
        else list(DANGER_WL_M.keys())
    )

    print("=" * 72)
    print("Corrected GloFAS ensemble plotting")
    print(f"Forecast date: {date_str}")
    print(f"Corrected dir: {corrected_dir}")
    print(f"Plot dir:      {plot_dir}")
    print(f"Model dir:     {model_dir}")
    print("=" * 72)

    rows: list[dict[str, object]] = []
    failures = 0

    for station in stations:
        try:
            rows.append(
                plot_station(
                    date_str=date_str,
                    station_input=station,
                    corrected_dir=corrected_dir,
                    plot_dir=plot_dir,
                    model_dir=model_dir,
                )
            )
        except Exception as exc:
            failures += 1
            print(f"[ERROR] {STATION_DISPLAY.get(station, station)}: {exc}")
            rows.append(
                {
                    "station": station,
                    "station_name": STATION_DISPLAY.get(station, station),
                    "danger_wl_m": DANGER_WL_M.get(station, np.nan),
                    "danger_q_m3s": np.nan,
                    "corrected_csv": "",
                    "plot_file": "",
                    "status": f"failed: {exc}",
                }
            )

    summary_path = Path(plot_dir) / f"danger_level_discharge_{date_str}.csv"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(summary_path, index=False)
    print(f"\n[SUMMARY] Saved: {summary_path}")
    print(f"[SUMMARY] Success: {len(stations) - failures} | Failed: {failures}")

    if station_arg and failures:
        sys.exit(1)


if __name__ == "__main__":
    main()
