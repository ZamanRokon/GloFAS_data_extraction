#!/usr/bin/env python3
"""Final station plots: corrected GloFAS forecast vs history, and vs recent observations.

Two PNGs per station, written to plots/final/<YYYYMMDD>/:

1. <station>_<date>_climatology.png
   Historical normal range (25-75th percentile, grey band) and historical median
   (grey line) for each calendar day, with the corrected forecast on top
   (10-90th percentile of the 51 members as a blue band, ensemble median as a
   blue line).

2. <station>_<date>_obs_forecast.png
   Last 15 days of observed daily discharge (black) followed by the same
   forecast band and median, over the same historical band and median.

Titles are centred, legends sit to the right of each plot (vertically centred); the x-axis starts and ends exactly at
the first and last plotted dates.

Danger-level discharge (dashed red) is drawn only across dates in May-October.
If no plotted date is in that window the line is left out and the y-axis is
fitted to the data alone.

Historical discharge
--------------------
Read from csv_file/obs_discharge.xlsx (one sheet per station: Date, discharge).
Dates missing from the workbook - including stations whose sheet is empty - are
filled with daily discharge computed from wl_data/<station>.csv: the 06:00
water level of each day through the station rating curve (the same value the
bias correction uses for day 1). Only dates
before the forecast issue date are used for the historical statistics, which
pool all years within +/-7 days of each calendar day. The merged series is
written to csv_file/hist_discharge/<station>_daily_Q.csv with a `source` column.

Usage
-----
    python scripts/plot_forecast_climatology.py YYYYMMDD [station]
"""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

import joblib
import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import numpy as np
import pandas as pd
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

warnings.filterwarnings("ignore", category=UserWarning)

REPO_ROOT = Path(__file__).resolve().parents[1]

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
STATIONS = ["bahadurabad", "dalia", "hardinge_bridge", "amalshid", "sheola", "sunamganj"]

DISPLAY = {
    "bahadurabad": "Bahadurabad",
    "dalia": "Dalia",
    "hardinge_bridge": "Hardinge Bridge",
    "amalshid": "Amalshid",
    "sheola": "Sheola",
    "sunamganj": "Sunamganj",
}

DANGER_WL_M = {
    "sheola": 13.05,
    "sunamganj": 7.80,
    "hardinge_bridge": 13.80,
    "amalshid": 15.40,
    "bahadurabad": 19.05,
    "dalia": 52.15,
}

DANGER_MONTHS = set(range(5, 11))  # May..October
OBS_DAYS = 15                       # observed days shown before the forecast
OBS_TIME = "06:00:00"               # daily observation time (BD), same as the bias correction
CLIM_HALF_WINDOW = 7                # +/- days pooled around each calendar day
DPI = 300

POLY_STATIONS = {
    "bahadurabad": [(float("inf"), 0.5012, 3.5061, 4.2019)],
    "amalshid": [(float("inf"), 1.151, 0.0, 2.68997)],
}
EXP_STATIONS = {"hardinge_bridge": (155.45, 0.4475)}
ML_STATIONS = {"sheola", "sunamganj"}

ENS_COLS = [f"en_{i:02d}" for i in range(51)]

# History is kept light so the forecast stays the focus.
C_HIST_BAND = "#f0f0f0"
C_HIST_MED = "#969696"
C_HIST_EDGE = "#c8c8c8"
C_FC_BAND = "#6baed6"
FC_BAND_ALPHA = 0.45
C_FC_MED = "#08519c"
C_OBS = "#111111"
C_DANGER = "#a50f15"


# ---------------------------------------------------------------------------
# Rating curves (vectorised; same equations as ecorr_blending_glofas.py)
# ---------------------------------------------------------------------------
_ML_CACHE: dict[str, tuple] = {}


def _load_ml(station: str, model_dir: Path):
    if station not in _ML_CACHE:
        model = joblib.load(model_dir / f"{station}_model.joblib")
        scaler = joblib.load(model_dir / f"{station}_scaler.joblib")
        _ML_CACHE[station] = (model, scaler)
    return _ML_CACHE[station]


def wl_to_q(station: str, wl, times: pd.DatetimeIndex, model_dir: Path) -> np.ndarray:
    wl = np.asarray(wl, dtype=float)
    if station == "dalia":
        hi = wl >= 51.0
        q = np.empty_like(wl)
        q[hi] = 6.6847e1 * np.power(np.maximum(wl[hi] - 48.45, 0), 2.7979)
        q[~hi] = 5.5531e-3 * np.power(np.maximum(wl[~hi] - 44.00, 0), 5.6958)
        return q
    if station in POLY_STATIONS:
        _, c, a, n = POLY_STATIONS[station][0]
        return c * np.power(np.maximum(wl - a, 0), n)
    if station in EXP_STATIONS:
        a, b = EXP_STATIONS[station]
        return a * np.exp(b * wl)
    if station in ML_STATIONS:
        model, scaler = _load_ml(station, model_dir)
        x = np.column_stack([wl, times.year.to_numpy(), times.month.to_numpy()]).astype(float)
        return model.predict(scaler.transform(x))
    raise ValueError(f"No rating curve for {station}")


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------
def load_wl(station: str, wl_dir: Path) -> pd.DataFrame:
    df = pd.read_csv(wl_dir / f"{station}.csv", sep=None, engine="python").iloc[:, :2]
    df.columns = ["timestamp", "WL"]
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True, errors="coerce").dt.tz_localize(None)
    df["WL"] = pd.to_numeric(df["WL"], errors="coerce")
    return df.dropna().sort_values("timestamp").reset_index(drop=True)


def daily_q_from_wl(station: str, wl_dir: Path, model_dir: Path) -> pd.Series:
    """Daily discharge = the OBS_TIME (06:00) water level of each day through
    the rating curve - the same value the bias correction uses for day 1, so
    the observed line and the corrected forecast meet exactly. Days without a
    06:00 reading are left out."""
    wl = load_wl(station, wl_dir)
    wl = wl[wl["timestamp"].dt.strftime("%H:%M:%S") == OBS_TIME]
    wl = wl.drop_duplicates("timestamp", keep="last")
    q = wl_to_q(station, wl["WL"].to_numpy(), pd.DatetimeIndex(wl["timestamp"]), model_dir)
    return pd.Series(q, index=wl["timestamp"].dt.normalize().to_numpy(), name="Q")


def load_obs_sheet(station: str, xlsx: Path) -> pd.Series:
    if not xlsx.exists():
        return pd.Series(dtype=float)
    try:
        df = pd.read_excel(xlsx, sheet_name=station)
    except ValueError:
        return pd.Series(dtype=float)
    if df.empty or df.shape[1] < 2:
        return pd.Series(dtype=float)
    df = df.iloc[:, :2]
    df.columns = ["date", "Q"]
    df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.normalize()
    df["Q"] = pd.to_numeric(df["Q"], errors="coerce")
    df = df.dropna()
    return df[df["Q"] >= 0].groupby("date")["Q"].mean()


def build_history(station: str, xlsx: Path, wl_dir: Path, model_dir: Path, out_dir: Path):
    """Return (merged history for the statistics, 06:00 WL-derived series)."""
    obs = load_obs_sheet(station, xlsx)
    rc = daily_q_from_wl(station, wl_dir, model_dir)
    extra = rc[~rc.index.isin(obs.index)]
    hist = pd.concat([
        pd.DataFrame({"Q": obs, "source": "obs_xlsx"}),
        pd.DataFrame({"Q": extra, "source": "wl_rating_curve"}),
    ]).sort_index()
    hist.index.name = "date"
    out_dir.mkdir(parents=True, exist_ok=True)
    hist.to_csv(out_dir / f"{station}_daily_Q.csv")
    return hist, rc


def load_forecast(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index("date").sort_index()
    ens = df[[c for c in ENS_COLS if c in df.columns]].apply(pd.to_numeric, errors="coerce").clip(lower=0)
    q = ens.to_numpy()
    return pd.DataFrame(
        {
            "p10": np.nanpercentile(q, 10, axis=1),
            "p50": np.nanpercentile(q, 50, axis=1),
            "p90": np.nanpercentile(q, 90, axis=1),
        },
        index=df.index,
    )


# ---------------------------------------------------------------------------
# Historical statistics by calendar day
# ---------------------------------------------------------------------------
def _noleap_doy(dates: pd.DatetimeIndex) -> np.ndarray:
    """Day of year on a 365-day calendar (29 Feb shares 28 Feb's slot)."""
    doy = dates.dayofyear.to_numpy().copy()
    doy[dates.is_leap_year & (dates.month > 2)] -= 1
    return doy


def climatology_for(dates: pd.DatetimeIndex, hist: pd.Series) -> pd.DataFrame:
    h_doy = _noleap_doy(pd.DatetimeIndex(hist.index))
    vals = hist.to_numpy()
    rows = []
    for d in _noleap_doy(dates):
        dist = np.abs(h_doy - d)
        sample = vals[np.minimum(dist, 365 - dist) <= CLIM_HALF_WINDOW]
        rows.append(np.percentile(sample, [25, 50, 75]) if sample.size else [np.nan] * 3)
    return pd.DataFrame(rows, index=dates, columns=["p25", "p50", "p75"])


# ---------------------------------------------------------------------------
# Plot helpers
# ---------------------------------------------------------------------------
def danger_spans(dates: pd.DatetimeIndex) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """Contiguous runs of dates inside May-October, padded by half a day."""
    spans, start, prev = [], None, None
    for d in dates:
        inside = d.month in DANGER_MONTHS
        if inside and start is None:
            start = d
        if not inside and start is not None:
            spans.append((start, prev))
            start = None
        prev = d
    if start is not None:
        spans.append((start, prev))
    half = pd.Timedelta(hours=12)
    return [(a - half, b + half) for a, b in spans]


def draw_danger(ax, dates, danger_q, danger_wl):
    spans = danger_spans(dates)
    for a, b in spans:
        ax.hlines(danger_q, a, b, colors=C_DANGER, linestyles="--", linewidth=1.5, zorder=6)
    if not spans:
        return None
    return Line2D([], [], color=C_DANGER, ls="--", lw=1.5,
                  label=f"Danger level {danger_q:,.0f} m³/s (WL {danger_wl:.2f} m)")


def fit_ylim(ax, arrays, danger_q=None):
    vals = np.concatenate([np.asarray(a, dtype=float).ravel() for a in arrays])
    vals = vals[np.isfinite(vals)]
    lo, hi = vals.min(), vals.max()
    if danger_q is not None:
        lo, hi = min(lo, danger_q), max(hi, danger_q)
    span = max(hi - lo, abs(hi) * 0.05, 1.0)
    ax.set_ylim(max(0.0, lo - 0.08 * span), hi + 0.10 * span)


def finish_axes(ax, title, handles, tick_interval, x0, x1, title_pad=6):
    half = pd.Timedelta(hours=12)
    ax.set_xlim(x0 - half, x1 + half)  # no empty margin before the first / after the last date
    ax.set_title(title, loc="center", fontsize=12, pad=title_pad)
    ax.set_ylabel("Discharge (m³/s)")
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
    ax.xaxis.set_major_locator(mdates.DayLocator(interval=tick_interval))
    ax.xaxis.set_minor_locator(mdates.DayLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d-%b"))
    plt.setp(ax.get_xticklabels(), rotation=45, ha="right")
    ax.grid(True, axis="y", color="#e5e5e5", linewidth=0.6)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.legend(handles=handles, loc="center left", bbox_to_anchor=(1.01, 0.5),
              frameon=False, fontsize=9)


def history_layers(ax, clim):
    ax.fill_between(clim.index, clim["p25"], clim["p75"], color=C_HIST_BAND, lw=0, zorder=1)
    # Edges and median are drawn above the forecast band so the historical
    # range stays readable where the two overlap.
    for col in ("p25", "p75"):
        ax.plot(clim.index, clim[col], color=C_HIST_EDGE, lw=0.8, zorder=4)
    ax.plot(clim.index, clim["p50"], color=C_HIST_MED, lw=1.2, ls=(0, (5, 3)), zorder=4)
    return [
        Patch(facecolor=C_HIST_BAND, edgecolor=C_HIST_EDGE, lw=0.8, label="Historical normal (25–75%)"),
        Line2D([], [], color=C_HIST_MED, lw=1.2, ls=(0, (5, 3)), label="Historical median"),
    ]


def forecast_layers(ax, fc):
    ax.fill_between(fc.index, fc["p10"], fc["p90"], color=C_FC_BAND, alpha=FC_BAND_ALPHA, lw=0, zorder=3)
    ax.plot(fc.index, fc["p50"], color=C_FC_MED, lw=2.2, zorder=5)
    return [
        Patch(color=C_FC_BAND, alpha=FC_BAND_ALPHA, label="Forecast range (10–90%)"),
        Line2D([], [], color=C_FC_MED, lw=2.2, label="Forecast median"),
    ]


# ---------------------------------------------------------------------------
# Plot 1: forecast vs historical normal range
# ---------------------------------------------------------------------------
def plot_climatology(station, issue, fc, hist, danger_q, danger_wl, out_path, src=""):
    clim = climatology_for(fc.index, hist["Q"])
    years = sorted(set(hist.index.year))

    fig, ax = plt.subplots(figsize=(12, 6))
    handles = history_layers(ax, clim)
    handles += forecast_layers(ax, fc)

    danger = draw_danger(ax, fc.index, danger_q, danger_wl)
    if danger:
        handles.append(danger)
    fit_ylim(ax, [clim[["p25", "p75"]], fc[["p10", "p90"]]], danger_q if danger else None)

    finish_axes(
        ax,
        f"{DISPLAY[station]} – forecast vs historical discharge\n"
        f"Issued {issue:%d %b %Y}  ·  history {years[0]}–{years[-1]}{src}",
        handles,
        tick_interval=2,
        x0=fc.index.min(),
        x1=fc.index.max(),
    )
    fig.savefig(out_path, dpi=DPI, bbox_inches="tight")
    plt.close(fig)


# ---------------------------------------------------------------------------
# Plot 2: last 15 days observed + forecast
# ---------------------------------------------------------------------------
def plot_obs_forecast(station, issue, fc, hist, hist_clim, danger_q, danger_wl, out_path, src="") -> pd.Series:
    start = issue - pd.Timedelta(days=OBS_DAYS - 1)
    # Daily index so missing days show as gaps rather than being bridged.
    obs = hist["Q"].reindex(pd.date_range(start, issue, freq="D"))
    all_dates = pd.date_range(start, fc.index.max(), freq="D")
    clim = climatology_for(all_dates, hist_clim["Q"])
    years = sorted(set(hist_clim.index.year))

    fig, ax = plt.subplots(figsize=(12, 6))
    split = issue - pd.Timedelta(hours=12)
    ax.axvline(split, color="#999999", lw=0.9, zorder=1)
    ax.text(split, 1.0, "Observed  ", transform=ax.get_xaxis_transform(),
            ha="right", va="bottom", fontsize=9, color="#555555")
    ax.text(split, 1.0, "  Forecast", transform=ax.get_xaxis_transform(),
            ha="left", va="bottom", fontsize=9, color="#555555")

    handles = history_layers(ax, clim)
    handles += forecast_layers(ax, fc)
    ax.plot(obs.index, obs.values, color=C_OBS, lw=2.0, marker="o", ms=3.5, zorder=6)
    n_missing = int(obs.isna().sum())
    obs_label = "Observed" + (f" ({n_missing} day{'s' if n_missing > 1 else ''} missing)" if n_missing else "")
    handles.insert(0, Line2D([], [], color=C_OBS, lw=2.0, marker="o", ms=3.5, label=obs_label))

    danger = draw_danger(ax, all_dates, danger_q, danger_wl)
    if danger:
        handles.append(danger)
    fit_ylim(ax, [clim[["p25", "p75"]], fc[["p10", "p90"]], obs.values], danger_q if danger else None)

    finish_axes(
        ax,
        f"{DISPLAY[station]} – last {OBS_DAYS} days observed and forecast\n"
        f"Issued {issue:%d %b %Y}  ·  history {years[0]}–{years[-1]}{src}",
        handles,
        tick_interval=3,
        title_pad=20,  # room for the Observed / Forecast labels
        x0=start,
        x1=fc.index.max(),
    )
    fig.savefig(out_path, dpi=DPI, bbox_inches="tight")
    plt.close(fig)
    return obs.dropna()


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------
def run_station(station: str, date_str: str, paths: dict) -> dict:
    issue = pd.to_datetime(date_str, format="%Y%m%d")
    fc = load_forecast(paths["corrected"] / f"Corr_GloFAS_{station}_{date_str}.csv")

    hist_all, wl_q = build_history(station, paths["xlsx"], paths["wl"], paths["rc"], paths["hist_out"])
    hist_clim = hist_all[hist_all.index < issue]

    danger_wl = DANGER_WL_M[station]
    danger_q = float(wl_to_q(station, [danger_wl], pd.DatetimeIndex([issue]), paths["rc"])[0])

    # Flag forecasts that came from the Open-Meteo fallback instead of EWDS.
    src = "  ·  GloFAS via Open-Meteo" if (paths["raw"] / "SOURCE.txt").exists() else ""

    paths["plots"].mkdir(parents=True, exist_ok=True)
    p1 = paths["plots"] / f"{station}_{date_str}_climatology.png"
    p2 = paths["plots"] / f"{station}_{date_str}_obs_forecast.png"
    plot_climatology(station, issue, fc, hist_clim, danger_q, danger_wl, p1, src)
    # The observed line always uses the 06:00 WL-derived values (never the
    # workbook), so it matches the value the bias correction used for day 1.
    obs = plot_obs_forecast(station, issue, fc, wl_q.to_frame("Q"), hist_clim, danger_q, danger_wl, p2, src)

    n_xlsx = int((hist_clim["source"] == "obs_xlsx").sum())
    n_rc = int((hist_clim["source"] == "wl_rating_curve").sum())
    print(f"[DONE] {DISPLAY[station]:16s} history: {n_xlsx} days xlsx + {n_rc} days WL->Q | "
          f"observed days plotted: {len(obs)}/{OBS_DAYS}")
    return {
        "station": station, "danger_wl_m": danger_wl, "danger_q_m3s": round(danger_q, 1),
        "hist_days_xlsx": n_xlsx, "hist_days_wl_rc": n_rc,
        "hist_start": hist_clim.index.min().date(), "hist_end": hist_clim.index.max().date(),
        "obs_days_plotted": len(obs), "plot_climatology": str(p1), "plot_obs_forecast": str(p2),
        "forecast_source": "open-meteo" if src else "ewds",
        "status": "success",
    }


def main() -> None:
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    date_str = sys.argv[1]
    pd.to_datetime(date_str, format="%Y%m%d")
    stations = [sys.argv[2]] if len(sys.argv) > 2 else STATIONS

    paths = {
        "corrected": REPO_ROOT / "csv_file" / "corrected" / date_str,
        "raw": REPO_ROOT / "csv_file" / "raw" / date_str,
        "xlsx": REPO_ROOT / "csv_file" / "obs_discharge.xlsx",
        "wl": REPO_ROOT / "wl_data",
        "rc": REPO_ROOT / "rc_curve",
        "hist_out": REPO_ROOT / "csv_file" / "hist_discharge",
        "plots": REPO_ROOT / "plots" / "final" / date_str,
    }

    print("=" * 72)
    print(f"Final forecast plots | issue date {date_str}")
    print("=" * 72)
    rows, failures = [], 0
    for st in stations:
        try:
            rows.append(run_station(st, date_str, paths))
        except Exception as exc:  # keep going with the other stations
            failures += 1
            print(f"[ERROR] {st}: {exc}")
            rows.append({"station": st, "status": f"failed: {exc}"})

    paths["plots"].mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(paths["plots"] / f"summary_{date_str}.csv", index=False)
    print(f"[SUMMARY] Success: {len(stations) - failures} | Failed: {failures}")
    if len(stations) == 1 and failures:
        sys.exit(1)


if __name__ == "__main__":
    main()
