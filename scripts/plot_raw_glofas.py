#!/usr/bin/env python3
"""Plot raw GloFAS ensemble forecasts.

Plot contents
-------------
- en_00: deterministic IFS control forecast (IFS-CF), shown as a line.
- en_01 ... en_50: perturbed forecasts (IFS-PF), shown as one box plot per date.
- Danger-level discharge is added where a station rating curve is configured.

Usage
-----
Plot every raw station available for a date:
    python scripts/plot_raw_glofas.py 20260808

Plot one station:
    python scripts/plot_raw_glofas.py 20260808 chhatak

Optional custom folders:
    python scripts/plot_raw_glofas.py YYYYMMDD [station] [raw_dir] [plot_dir] [model_dir]
"""

from __future__ import annotations

import re
import sys
import os
import shutil
import tempfile
from pathlib import Path

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


# ---------------------------------------------------------------------------
# Main paths
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parents[1]

DEFAULT_RAW_ROOT = BASE_DIR / "csv_file" / "raw"
DEFAULT_PLOT_DIR = BASE_DIR / "plots" / "raw"
DEFAULT_MODEL_DIR = BASE_DIR / "rc_curve"


# ---------------------------------------------------------------------------
# Danger levels and rating curves
# These are kept identical to plot_corrected_glofas.py.
# ---------------------------------------------------------------------------
DANGER_WL_M = {
    "sheola": 13.05,
    "sunamganj": 7.80,
    "hardinge_bridge": 13.80,
    "amalshid": 15.40,
    "bahadurabad": 19.05,
    "dalia": 52.15,
}

POLY_STATIONS = {
    "bahadurabad": [(float("inf"), 0.5012, 3.5061, 4.2019)],
    "amalshid": [(float("inf"), 1.151, 0.0, 2.68997)],
}

EXP_STATIONS = {
    "hardinge_bridge": (155.45, 0.4475),
}

ML_STATIONS = {"sheola", "sunamganj"}

NUM_ENS = 51
PF_COLUMNS = [f"en_{i:02d}" for i in range(1, NUM_ENS)]


# ---------------------------------------------------------------------------
# Station helpers
# ---------------------------------------------------------------------------
def canonical_station(station: str) -> str:
    """Normalize station text to the filename-style station key."""
    station = station.strip().lower()
    station = station.replace("-", "_").replace(" ", "_")
    station = re.sub(r"_+", "_", station)

    aliases = {
        "hardinge": "hardinge_bridge",
        "hardinge_bridge": "hardinge_bridge",
        "bhairab": "bhairab_bazar",
        "bhairab_bazar": "bhairab_bazar",
    }
    return aliases.get(station, station)


def display_station(station: str) -> str:
    """Convert a filename-style station key to a plot title."""
    special = {
        "hardinge_bridge": "Hardinge Bridge",
        "bhairab_bazar": "Bhairab Bazar",
    }
    if station in special:
        return special[station]
    return station.replace("_", " ").title()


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


def ml_q(wl: float, station: str, date_str: str, model_dir: Path) -> float:
    """ML rating curve using [WL, year, month]."""
    model_path = model_dir / f"{station}_model.joblib"
    scaler_path = model_dir / f"{station}_scaler.joblib"

    missing = [str(p) for p in (model_path, scaler_path) if not p.exists()]
    if missing:
        raise FileNotFoundError(
            "ML rating-curve file(s) missing: " + ", ".join(missing)
        )

    model = joblib.load(model_path)
    scaler = joblib.load(scaler_path)

    year = int(date_str[:4])
    month = int(date_str[4:6])

    # Preserve feature names if the scaler was fitted from a DataFrame.
    # This removes sklearn's:
    # "X does not have valid feature names..." warning.
    if hasattr(scaler, "feature_names_in_"):
        feature_names = list(scaler.feature_names_in_)

        values_by_name = {
            "wl": wl,
            "waterlevel": wl,
            "water_level": wl,
            "year": year,
            "month": month,
        }

        row = {}
        for name in feature_names:
            key = str(name).strip().lower()
            if key in values_by_name:
                row[name] = values_by_name[key]
            else:
                raise ValueError(
                    f"Unsupported scaler feature '{name}' for {station}. "
                    f"Expected WL/year/month-type features."
                )

        x_input = pd.DataFrame([row], columns=feature_names)
    else:
        x_input = np.array([[wl, year, month]], dtype=float)

    x_scaled = scaler.transform(x_input)
    q = float(model.predict(x_scaled)[0])

    if not np.isfinite(q):
        raise ValueError(
            f"Rating curve returned non-finite danger discharge for "
            f"{station}: {q}"
        )

    if q < 0:
        raise ValueError(
            f"Rating curve returned negative danger discharge for "
            f"{station}: {q:.3f} m³/s"
        )

    return q


def danger_discharge(
    station: str,
    date_str: str,
    model_dir: Path,
) -> tuple[float, float] | None:
    """Return (danger WL, danger discharge), or None if not configured."""
    if station not in DANGER_WL_M:
        return None

    wl = DANGER_WL_M[station]

    if station == "dalia":
        q = dalia_q(wl)

    elif station in POLY_STATIONS:
        q = poly_q(wl, POLY_STATIONS[station])

    elif station in EXP_STATIONS:
        a, b = EXP_STATIONS[station]
        q = exp_q(wl, a, b)

    elif station in ML_STATIONS:
        q = ml_q(wl, station, date_str, model_dir)

    else:
        return None

    return wl, q


# ---------------------------------------------------------------------------
# Input
# ---------------------------------------------------------------------------
def locate_raw_csv(raw_dir: Path, station: str, date_str: str) -> Path:
    path = raw_dir / f"GloFAS_{station}_{date_str}.csv"
    if not path.exists():
        raise FileNotFoundError(f"Raw GloFAS CSV not found: {path}")
    return path


def discover_stations(raw_dir: Path, date_str: str) -> list[str]:
    """Discover all GloFAS_<station>_<YYYYMMDD>.csv files."""
    pattern = f"GloFAS_*_{date_str}.csv"
    stations = []

    prefix = "GloFAS_"
    suffix = f"_{date_str}.csv"

    for path in sorted(raw_dir.glob(pattern)):
        name = path.name
        if name.startswith(prefix) and name.endswith(suffix):
            station = name[len(prefix):-len(suffix)]
            if station:
                stations.append(station)

    return stations


def load_raw_csv(csv_path: Path) -> pd.DataFrame:
    df = pd.read_csv(csv_path)

    if "date" not in df.columns:
        raise ValueError(f"Missing 'date' column in {csv_path}")

    required = ["en_00", *PF_COLUMNS]
    missing = [col for col in required if col not in df.columns]

    if missing:
        raise ValueError(
            f"Missing {len(missing)} ensemble column(s) in {csv_path}: "
            + ", ".join(missing[:10])
        )

    df["date"] = pd.to_datetime(df["date"], errors="coerce")

    for col in required:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df = (
        df.dropna(subset=["date"])
        .sort_values("date")
        .reset_index(drop=True)
    )

    if df.empty:
        raise ValueError(f"No valid forecast dates in {csv_path}")

    if df[required].isna().all(axis=None):
        raise ValueError(f"No valid ensemble discharge values in {csv_path}")

    return df


# ---------------------------------------------------------------------------
# Robust figure saving
# ---------------------------------------------------------------------------
def save_figure_robust(fig, output_path: Path, dpi: int = 900) -> None:
    """Save a figure, retrying through a temporary file if direct save fails."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        fig.savefig(
            output_path,
            dpi=dpi,
            bbox_inches="tight",
        )
        return

    except OSError as exc:
        if getattr(exc, "errno", None) != 22:
            raise

        print(
            f"[WARNING] Direct save failed with Errno 22: {output_path}"
        )
        print("[WARNING] Retrying through a temporary file...")

    tmp_name = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix="glofas_plot_",
            suffix=".png",
            delete=False,
        ) as tmp:
            tmp_name = tmp.name

        fig.savefig(
            tmp_name,
            dpi=dpi,
            bbox_inches="tight",
        )

        # Copy the completed binary PNG onto the mounted Windows filesystem.
        shutil.copyfile(tmp_name, output_path)

        # Confirm it was actually written.
        if not output_path.exists() or output_path.stat().st_size == 0:
            raise OSError(
                f"Fallback copy did not create a valid file: {output_path}"
            )

        print("[WARNING] Fallback save succeeded.")

    finally:
        if tmp_name:
            try:
                os.remove(tmp_name)
            except OSError:
                pass


# ---------------------------------------------------------------------------
# Plotting
# ---------------------------------------------------------------------------
def plot_station(
    date_str: str,
    station: str,
    raw_dir: Path,
    plot_dir: Path,
    model_dir: Path,
) -> dict[str, object]:

    station = canonical_station(station)
    display_name = display_station(station)

    csv_path = locate_raw_csv(raw_dir, station, date_str)
    df = load_raw_csv(csv_path)

    plot_dir.mkdir(parents=True, exist_ok=True)
    output_path = plot_dir / date_str / f"GloFAS_{station}_{date_str}.png"

    dates = df["date"]
    date_positions = mdates.date2num(
        dates.to_numpy(dtype="datetime64[ns]")
    )

    # Each row gives the 50 perturbed members for one forecast date.
    pf_values = [
        row.dropna().to_numpy(dtype=float)
        for _, row in df[PF_COLUMNS].iterrows()
    ]

    fig, ax = plt.subplots(figsize=(15, 7.5))

    # ------------------------------------------------------------------
    # IFS-PF: en_01 ... en_50 as one daily box plot
    # ------------------------------------------------------------------
    ax.boxplot(
        pf_values,
        positions=date_positions,
        widths=0.55,
        manage_ticks=False,
        showfliers=False,
    )

    # ------------------------------------------------------------------
    # IFS-CF: en_00
    # ------------------------------------------------------------------
    cf_line, = ax.plot(
        dates,
        df["en_00"],
        marker="o",
        markersize=3.5,
        linewidth=1.8,
        label="IFS-CF",
        zorder=3,
    )

    # Dummy handle for the PF box plots.
    pf_handle, = ax.plot(
        [],
        [],
        marker="s",
        markersize=8,
        fillstyle="none",
        linestyle="None",
        label="IFS-PF",
    )

    legend_handles = [cf_line, pf_handle]

    # ------------------------------------------------------------------
    # Danger-level discharge, only for configured stations
    # ------------------------------------------------------------------
    danger_wl = np.nan
    danger_q = np.nan
    danger_status = "not configured"

    try:
        danger = danger_discharge(station, date_str, model_dir)

        if danger is not None:
            danger_wl, danger_q = danger

            danger_line = ax.axhline(
                danger_q,
                linestyle="--",
                color="darkred",
                linewidth=2.0,
                label=(
                    f"Danger-level discharge: {danger_q:,.2f} m³/s "
                    f"(WL {danger_wl:.2f} m)"
                ),
                zorder=2,
            )

            legend_handles.append(danger_line)
            danger_status = "plotted"

    except Exception as exc:
        # Do not fail the raw forecast plot only because the danger-level
        # rating-curve model is unavailable.
        danger_status = f"not plotted: {exc}"
        print(
            f"[WARNING] {display_name}: danger-level line skipped: {exc}"
        )

    # ------------------------------------------------------------------
    # Formatting
    # ------------------------------------------------------------------
    issue_date = pd.to_datetime(
        date_str,
        format="%Y%m%d",
    ).strftime("%d %B %Y")

    ax.set_title(
        f"Raw Ensemble Forecast – {display_name}\n"
        f"Forecast issued: {issue_date}"
    )

    ax.set_xlabel("Forecast date")
    ax.set_ylabel("Discharge (m³/s)")
    ax.grid(True, axis="y", linestyle=":", alpha=0.6)
    ax.set_ylim(bottom=0)

    ax.xaxis_date()
    ax.xaxis.set_major_locator(
        mdates.AutoDateLocator(minticks=6, maxticks=12)
    )
    ax.xaxis.set_major_formatter(
        mdates.DateFormatter("%d-%b")
    )

    fig.autofmt_xdate(rotation=45, ha="right")

    ax.legend(
        handles=legend_handles,
        loc="best",
        frameon=True,
    )

    fig.tight_layout()

    save_figure_robust(
        fig,
        output_path,
        dpi=900,
    )

    plt.close(fig)

    print(f"[DONE] {display_name}")
    print(f"       Raw CSV:        {csv_path}")

    if np.isfinite(danger_q):
        print(f"       Danger WL:      {danger_wl:.2f} m")
        print(f"       Danger Q:       {danger_q:,.2f} m³/s")
    else:
        print(f"       Danger line:    {danger_status}")

    print(f"       Plot:           {output_path}")

    return {
        "station": station,
        "station_name": display_name,
        "danger_wl_m": danger_wl,
        "danger_q_m3s": danger_q,
        "danger_status": danger_status,
        "raw_csv": str(csv_path),
        "plot_file": str(output_path),
        "status": "success",
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> None:

    if len(sys.argv) < 2:
        print(
            "Usage: python scripts/plot_raw_glofas.py YYYYMMDD "
            "[station] [raw_dir] [plot_dir] [model_dir]"
        )
        sys.exit(1)

    date_str = sys.argv[1]

    # Validate date format.
    pd.to_datetime(
        date_str,
        format="%Y%m%d",
        errors="raise",
    )

    station_arg = (
        canonical_station(sys.argv[2])
        if len(sys.argv) > 2 and sys.argv[2].strip()
        else ""
    )

    raw_dir = (
        Path(sys.argv[3])
        if len(sys.argv) > 3
        else DEFAULT_RAW_ROOT / date_str
    )

    plot_dir = (
        Path(sys.argv[4])
        if len(sys.argv) > 4
        else DEFAULT_PLOT_DIR
    )

    model_dir = (
        Path(sys.argv[5])
        if len(sys.argv) > 5
        else DEFAULT_MODEL_DIR
    )

    if not raw_dir.exists():
        raise FileNotFoundError(
            f"Raw forecast directory does not exist: {raw_dir}"
        )

    if station_arg:
        stations = [station_arg]
    else:
        stations = discover_stations(raw_dir, date_str)

    if not stations:
        raise FileNotFoundError(
            f"No GloFAS raw CSV files found in {raw_dir} "
            f"for {date_str}"
        )

    print("=" * 76)
    print("Raw GloFAS ensemble plotting")
    print(f"Forecast date: {date_str}")
    print(f"Raw directory: {raw_dir}")
    print(f"Plot directory: {plot_dir}")
    print(f"Model directory: {model_dir}")
    print(f"Stations found: {len(stations)}")
    print("=" * 76)

    rows = []
    failures = 0

    for station in stations:
        try:
            rows.append(
                plot_station(
                    date_str=date_str,
                    station=station,
                    raw_dir=raw_dir,
                    plot_dir=plot_dir,
                    model_dir=model_dir,
                )
            )

        except Exception as exc:
            failures += 1

            display_name = display_station(station)

            print(f"[ERROR] {display_name}: {exc}")

            rows.append(
                {
                    "station": station,
                    "station_name": display_name,
                    "danger_wl_m": np.nan,
                    "danger_q_m3s": np.nan,
                    "danger_status": "",
                    "raw_csv": "",
                    "plot_file": "",
                    "status": f"failed: {exc}",
                }
            )

    # Save one summary for this forecast issue date.
    summary_path = (
        plot_dir / date_str / f"raw_glofas_plot_summary_{date_str}.csv"
    )
    summary_path.parent.mkdir(parents=True, exist_ok=True)

    pd.DataFrame(rows).to_csv(
        summary_path,
        index=False,
    )

    print()
    print("=" * 76)
    print(f"[SUMMARY] Saved:   {summary_path}")
    print(
        f"[SUMMARY] Success: {len(stations) - failures} | "
        f"Failed: {failures}"
    )
    print("=" * 76)

    if station_arg and failures:
        sys.exit(1)


if __name__ == "__main__":
    main()
