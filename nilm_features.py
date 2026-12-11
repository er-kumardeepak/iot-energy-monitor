"""Shared causal feature engineering and schema adapters for Voltix NILM & Forecasting."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
import numpy as np
import pandas as pd

AGG_COLS = [
    "aggregate_kw",
    "aggregate_kvar",
    "aggregate_kva",
    "aggregate_pf",
    "aggregate_voltage_v",
    "aggregate_hz",
]

KW_LAGS_MIN = (1, 2, 3, 5, 10, 15, 30, 60)
ROLL_WINDOWS_MIN = (5, 15, 60)


def appliance_columns(df: pd.DataFrame) -> List[str]:
    """Appliance slugs, in column order, that have both _kw and _state columns."""
    return [
        c[: -len("_kw")]
        for c in df.columns
        if c.endswith("_kw")
        and not c.startswith(("aggregate", "total", "residual"))
        and f"{c[:-3]}_state" in df.columns
    ]


def dataframe_from_db_readings(
    rows: List[Dict[str, Any]],
    resample_interval_s: Optional[float] = None,
) -> pd.DataFrame:
    """Convert raw TelemetryRecord dicts from voltix_energy.db into the NILM aggregate schema."""
    if not rows:
        return pd.DataFrame(columns=["timestamp_ms", "timestamp_iso", *AGG_COLS])

    raw = pd.DataFrame(rows).sort_values("timestamp_ms", kind="mergesort").reset_index(drop=True)

    em2m_kw = pd.to_numeric(raw.get("em2m_kw", 0.0), errors="coerce").fillna(0.0)
    em4m_kw = pd.to_numeric(raw.get("em4m_kw", 0.0), errors="coerce").fillna(0.0)
    em2m_kvar = pd.to_numeric(raw.get("em2m_kvar", 0.0), errors="coerce").fillna(0.0)
    em4m_kvar = pd.to_numeric(raw.get("em4m_kvar", 0.0), errors="coerce").fillna(0.0)
    em2m_kva = pd.to_numeric(raw.get("em2m_kva", 0.0), errors="coerce").fillna(0.0)
    em4m_kva = pd.to_numeric(raw.get("em4m_kva", 0.0), errors="coerce").fillna(0.0)
    em4m_v1 = pd.to_numeric(raw.get("em4m_v1", 0.0), errors="coerce").fillna(0.0)
    em2m_v = pd.to_numeric(raw.get("em2m_v", 0.0), errors="coerce").fillna(0.0)
    em4m_hz = pd.to_numeric(raw.get("em4m_hz", 0.0), errors="coerce").fillna(0.0)
    em2m_hz = pd.to_numeric(raw.get("em2m_hz", 0.0), errors="coerce").fillna(0.0)
    em4m_pf = pd.to_numeric(raw.get("em4m_pf", 0.0), errors="coerce").fillna(0.0)
    em2m_pf = pd.to_numeric(raw.get("em2m_pf", 0.0), errors="coerce").fillna(0.0)

    agg_kw = (em2m_kw + em4m_kw).clip(lower=0.0)
    agg_kvar = em2m_kvar + em4m_kvar
    agg_kva = (em2m_kva + em4m_kva).clip(lower=0.0)

    computed_pf = np.where(agg_kva > 1e-4, agg_kw / agg_kva, np.where(em4m_pf > 0, em4m_pf, em2m_pf))
    agg_pf = np.clip(np.nan_to_num(computed_pf, nan=1.0), 0.0, 1.0)
    agg_v = np.where(em4m_v1 > 10.0, em4m_v1, em2m_v)
    agg_hz = np.where(em4m_hz > 10.0, em4m_hz, em2m_hz)

    ts_ms = pd.to_numeric(raw["timestamp_ms"], errors="coerce").astype("int64")
    dt = pd.to_datetime(ts_ms, unit="ms", utc=True)

    out = pd.DataFrame(
        {
            "timestamp_ms": ts_ms,
            "timestamp_iso": dt.dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "aggregate_kw": agg_kw.round(4),
            "aggregate_kvar": agg_kvar.round(4),
            "aggregate_kva": agg_kva.round(4),
            "aggregate_pf": np.round(agg_pf, 4),
            "aggregate_voltage_v": np.round(agg_v, 2),
            "aggregate_hz": np.round(agg_hz, 3),
        }
    )

    if resample_interval_s is not None and resample_interval_s > 0 and len(out) > 1:
        out = out.set_index(pd.to_datetime(out["timestamp_ms"], unit="ms", utc=True))
        freq = f"{int(round(resample_interval_s))}s"
        num = out[AGG_COLS].resample(freq).mean().dropna(how="all")
        if len(num) > 0:
            num = num.ffill().bfill()
            num = num.reset_index().rename(columns={"timestamp_ms": "dt"})
            dt_col = num.iloc[:, 0]
            ts_epoch_ms = ((dt_col - pd.Timestamp("1970-01-01", tz="UTC")) // pd.Timedelta("1ms")).astype("int64")
            res = pd.DataFrame(
                {
                    "timestamp_ms": ts_epoch_ms,
                    "timestamp_iso": dt_col.dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                }
            )
            for col in AGG_COLS:
                res[col] = num[col].to_numpy()
            return res

    return out


def build_refined_features(
    df: pd.DataFrame,
    interval_s: float = 60.0,
    allow_partial_warmup: bool = False,
) -> pd.DataFrame:
    """
    Causal multi-scale feature builder for NILM disaggregation & anomaly detection.
    Uses only current and past samples so it works identically offline and in live streams.
    """
    def samples(minutes: float) -> int:
        return max(1, int(round(minutes * 60.0 / max(1.0, float(interval_s)))))

    min_p = 1 if allow_partial_warmup else None

    feats: Dict[str, pd.Series] = {}
    kw = pd.to_numeric(df["aggregate_kw"], errors="coerce").astype(float)
    kvar = pd.to_numeric(df["aggregate_kvar"], errors="coerce").astype(float)
    kva = pd.to_numeric(df["aggregate_kva"], errors="coerce").astype(float)
    pf = pd.to_numeric(df["aggregate_pf"], errors="coerce").astype(float)
    volt = pd.to_numeric(df["aggregate_voltage_v"], errors="coerce").astype(float)
    hz = pd.to_numeric(df["aggregate_hz"], errors="coerce").astype(float)

    # 1. Multi-horizon lags
    for minutes in KW_LAGS_MIN:
        lag = samples(minutes)
        s = kw.shift(lag)
        if allow_partial_warmup:
            s = s.bfill()
        feats[f"kw_lag_{minutes}m"] = s

    # 2. Short-horizon deltas & step impulses (critical for kettle/microwave/geyser bursts)
    for m_step in (1, 2, 3, 5, 15):
        n_step = samples(m_step)
        d = kw - (kw.shift(n_step).bfill() if allow_partial_warmup else kw.shift(n_step))
        feats[f"kw_diff_{m_step}m"] = d
        if m_step == 1:
            feats["kw_abs_diff_1m"] = d.abs()
            feats["step_up_1m"] = d.clip(lower=0.0)
            feats["step_down_1m"] = (-d).clip(lower=0.0)

    lag1 = kw.shift(samples(1)).bfill() if allow_partial_warmup else kw.shift(samples(1))
    lag2 = kw.shift(samples(2)).bfill() if allow_partial_warmup else kw.shift(samples(2))
    feats["kw_local_peak"] = kw - 0.5 * (lag1 + lag2)

    # 3. Rolling statistics + robust median/quantiles across 5m, 15m, 60m
    for minutes in ROLL_WINDOWS_MIN:
        win = samples(minutes)
        mp = min_p if min_p is not None else win
        roll = kw.rolling(win, min_periods=mp)
        mean_s = roll.mean()
        std_s = roll.std().fillna(0.0)
        med_s = roll.median()
        feats[f"kw_mean_{minutes}m"] = mean_s
        feats[f"kw_std_{minutes}m"] = std_s
        feats[f"kw_median_{minutes}m"] = med_s
        feats[f"kw_min_{minutes}m"] = roll.min()
        feats[f"kw_max_{minutes}m"] = roll.max()
        feats[f"kw_ema_{minutes}m"] = kw.ewm(span=max(2, win), adjust=False).mean()

        if minutes >= 15:
            q25 = roll.quantile(0.25)
            q75 = roll.quantile(0.75)
            feats[f"kw_q25_{minutes}m"] = q25
            feats[f"kw_q75_{minutes}m"] = q75
            feats[f"kw_iqr_{minutes}m"] = q75 - q25

    win60 = samples(60)
    mp60 = min_p if min_p is not None else win60
    q10_60 = kw.rolling(win60, min_periods=mp60).quantile(0.10)
    q90_60 = kw.rolling(win60, min_periods=mp60).quantile(0.90)
    feats["kw_q10_60m"] = q10_60
    feats["kw_q90_60m"] = q90_60

    # Relative excess / burst ratios
    feats["kw_above_med_15m"] = kw - feats["kw_median_15m"]
    feats["kw_above_q10_60m"] = kw - q10_60
    feats["kw_zscore_15m"] = (kw - feats["kw_mean_15m"]) / (feats["kw_std_15m"] + 0.02)
    feats["kw_zscore_60m"] = (kw - feats["kw_mean_60m"]) / (feats["kw_std_60m"] + 0.02)
    feats["kw_slope_15m"] = feats["kw_diff_15m"] / float(samples(15))

    # 4. Electrical & reactive power signatures (separate resistive vs motor/compressor loads)
    win15 = samples(15)
    win5 = samples(5)
    mp15 = min_p if min_p is not None else win15
    mp5 = min_p if min_p is not None else win5

    for col_name, series in [
        ("aggregate_kw", kw),
        ("aggregate_kvar", kvar),
        ("aggregate_kva", kva),
        ("aggregate_pf", pf),
        ("aggregate_voltage_v", volt),
        ("aggregate_hz", hz),
    ]:
        feats[col_name] = series
        feats[f"{col_name}_mean_5m"] = series.rolling(win5, min_periods=mp5).mean()
        feats[f"{col_name}_mean_15m"] = series.rolling(win15, min_periods=mp15).mean()
        d1 = series - (series.shift(samples(1)).bfill() if allow_partial_warmup else series.shift(samples(1)))
        feats[f"{col_name}_diff_1m"] = d1

    kvar_med15 = kvar.rolling(win15, min_periods=mp15).median()
    feats["kvar_above_med_15m"] = kvar - kvar_med15
    feats["pf_x_kw"] = pf * kw
    feats["kvar_per_kw"] = kvar / (kw + 1e-3)
    feats["reactive_ratio"] = kvar / (kva + 1e-3)
    feats["apparent_excess"] = (kva - kw).clip(lower=0.0)
    feats["implied_reactive"] = np.sqrt(np.clip(kva**2 - kw**2, 0.0, None))
    feats["volt_droop"] = volt - 230.0
    feats["volt_droop_per_kw"] = feats["volt_droop"] / (kw + 0.05)

    # 5. Harmonic time-of-day & calendar features (causal)
    if "timestamp_iso" in df.columns and df["timestamp_iso"].notna().all():
        ts = pd.to_datetime(df["timestamp_iso"], utc=True)
    else:
        ts = pd.to_datetime(df["timestamp_ms"], unit="ms", utc=True)

    # Convert to local IST (+05:30) for routine alignment when UTC is given
    ts_local = ts.dt.tz_convert("Asia/Kolkata")
    seconds = ts_local.dt.hour * 3600 + ts_local.dt.minute * 60 + ts_local.dt.second
    angle1 = 2.0 * np.pi * seconds / 86400.0
    angle2 = 4.0 * np.pi * seconds / 86400.0
    feats["hour_sin"] = np.sin(angle1)
    feats["hour_cos"] = np.cos(angle1)
    feats["hour2_sin"] = np.sin(angle2)
    feats["hour2_cos"] = np.cos(angle2)
    feats["day_of_week"] = ts_local.dt.dayofweek.astype(float)
    feats["is_weekend"] = (ts_local.dt.dayofweek >= 5).astype(float)
    feats["interval_s"] = pd.Series(float(interval_s), index=df.index)

    return pd.DataFrame(feats, index=df.index)
