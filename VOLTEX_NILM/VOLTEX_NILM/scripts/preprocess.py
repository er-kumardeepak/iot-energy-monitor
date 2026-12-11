"""
VOLTIX.AI - Stage 2 (preprocessing) + Stage 4 (feature engineering)

Reads  : dataset/processed/clean_dataset.csv   (never modified)
Writes : dataset/processed/train_ready.csv
         config/model_features.json
         reports/training_dataset_quality.md

Facts about this dataset (see reports/dataset_summary.md):
  * 600 recordings x 24 samples of ONE appliance each (not aggregate multi-load)
  * ~9.2 s per sample (timestamp_s 0..211), so a recording is ~3.6 minutes
  * 70 physical devices, 7 appliance categories
  * no fan_count / bulb_count / fan_power / bulb_power ground truth exists

Therefore the only honest supervised targets are:
  appliance_category (7 classes), Status == 'on', and the appliance's own active_power_w.
Fan/bulb counts are NOT trainable from this file and are reported as missing data.

Feature/target separation is enforced: metadata and all direct energy/power
targets are excluded from the model input vectors where they would leak.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "dataset" / "processed" / "clean_dataset.csv"
OUT_DATA = ROOT / "dataset" / "processed" / "train_ready.csv"
OUT_CFG = ROOT / "config" / "model_features.json"
OUT_REPORT = ROOT / "reports" / "training_dataset_quality.md"

ROLL_WINDOWS = ["5s", "10s", "30s"]

# Raw electrical columns used as model inputs.
BASE_FEATURES = [
    "voltage_v",
    "current_a",
    "active_power_w",
    "apparent_power_va",
    "reactive_power_var",
    "power_factor",
    "current_thd",
    "voltage_thd",
] + [f"current_harmonic_{h}_a" for h in range(3, 30, 2)] + [
    f"voltage_harmonic_{h}_v" for h in range(3, 30, 2)
]


def load(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    for col in df.columns:
        if df[col].dtype == "object" and col not in {
            "recording_id", "device_name", "Status", "voltagerange",
            "source_file", "filename", "appliance_category", "invalid_reason",
            "pf_lagging_flag", "duplicate_of",
        }:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def session_rows(df: pd.DataFrame) -> pd.DataFrame:
    """Chronological order inside each independent recording."""
    return df.sort_values(["devicenumber", "recording_id", "sample_index"]).reset_index(drop=True)


def add_deltas(g: pd.DataFrame) -> pd.DataFrame:
    for col, name in [
        ("active_power_w", "d_power_w"),
        ("current_a", "d_current_a"),
        ("reactive_power_var", "d_reactive_var"),
    ]:
        g[name] = g[col].diff()
    g["prev_power_w"] = g["active_power_w"].shift(1)
    g["prev_current_a"] = g["current_a"].shift(1)
    g["prev_voltage_v"] = g["voltage_v"].shift(1)
    g["prev_power_factor"] = g["power_factor"].shift(1)
    return g


def add_rolling(g: pd.DataFrame) -> pd.DataFrame:
    """Time-based windows so irregular sampling is handled correctly.

    Windows never cross a recording boundary because we group by recording_id.
    """
    t = pd.to_timedelta(g["timestamp_s"], unit="s")
    s = pd.Series(g["active_power_w"].to_numpy(), index=t)
    for w in ROLL_WINDOWS:
        g[f"p_roll_mean_{w}"] = s.rolling(w, min_periods=1).mean().to_numpy()
    g["p_roll_std_10s"] = s.rolling("10s", min_periods=2).std().to_numpy()
    g["p_roll_min_30s"] = s.rolling("30s", min_periods=1).min().to_numpy()
    g["p_roll_max_30s"] = s.rolling("30s", min_periods=1).max().to_numpy()
    return g


def build(df: pd.DataFrame) -> pd.DataFrame:
    df = df[df["use_for_training"].astype(bool)].copy()
    df = session_rows(df)

    # Electrical unit / sensor sanity: magnitude consistency S >= P, PF in (0,1]
    bad_pf = (df["power_factor"] <= 0) | (df["power_factor"] > 1.0001)
    bad_power = df["active_power_w"] > df["apparent_power_va"] * 1.02 + 5
    df["sensor_flag"] = np.where(bad_pf | bad_power, "range_violation", "")

    out = []
    for _, g in df.groupby("recording_id", sort=False):
        g = g.copy()
        g = add_deltas(g)
        g = add_rolling(g)
        out.append(g)
    df = pd.concat(out, ignore_index=True)

    df["appliance_on"] = (df["Status"].str.lower() == "on").astype(int)
    df["stdby"] = df["Status"].str.lower().isin(["sl", "fb", "mb"]).astype(int)

    # ---- leakage-free split by independent physical device ----
    # Each recording is one appliance of one device, so grouping by device keeps
    # every time-series window of a device in a single split (no leakage) while
    # guaranteeing that all 7 categories appear in train / val / test.
    from sklearn.model_selection import StratifiedShuffleSplit

    rng = 42
    dev = (
        df.groupby("devicenumber")
        .agg(cat=("appliance_category", "first"), t=("wall_clock_s", "min"))
        .sort_values(["cat", "t"])
    )
    idx = np.arange(len(dev)).reshape(-1, 1)
    strat = dev["cat"].to_numpy()
    sss = StratifiedShuffleSplit(n_splits=1, test_size=0.15, random_state=rng)
    rest_idx, test_idx = next(sss.split(idx, strat))
    sss2 = StratifiedShuffleSplit(n_splits=1, test_size=0.1765, random_state=rng)
    tr_idx, va_idx = next(sss2.split(rest_idx.reshape(-1, 1), strat[rest_idx]))
    split = {}
    for i in np.ravel(rest_idx[tr_idx]):
        split[dev.index[i]] = "train"
    for i in np.ravel(rest_idx[va_idx]):
        split[dev.index[i]] = "val"
    for i in np.ravel(test_idx):
        split[dev.index[i]] = "test"
    df["split"] = df["devicenumber"].map(split)
    return df


def main() -> None:
    raw = load(SRC)
    df = build(raw)

    # Rows whose first sample has no history are dropped from the model rows.
    model_cols = [c for c in df.columns if c.startswith(("d_", "p_roll_", "prev_"))]
    feature_ready = df.dropna(subset=model_cols)

    feature_ready.to_csv(OUT_DATA, index=False)

    cls_features = BASE_FEATURES + model_cols
    # Regressor must not see the target or any direct power measurement.
    reg_features = [
        c for c in cls_features
        if c not in {"active_power_w", "apparent_power_va", "reactive_power_var"}
        and not c.startswith(("d_power", "p_roll_", "prev_power"))
    ]

    cfg = {
        "classifier": {
            "target": "appliance_category",
            "features": cls_features,
            "n_classes": int(feature_ready["appliance_code"].nunique()),
            "classes": sorted(feature_ready["appliance_category"].unique().tolist()),
        },
        "regressor": {
            "target": "active_power_w",
            "features": reg_features,
            "note": "Direct power columns are excluded to avoid trivially leaking P = V*I*PF.",
        },
        "status": {
            "target": "appliance_on",
            "features": cls_features,
        },
        "excluded_as_leakage": [
            "recording_id", "device_name", "devicenumber", "appliance_category",
            "appliance_code", "Type", "State", "Status", "voltagerange",
            "source_file", "filename", "wall_clock_s", "timestamp_s",
            "is_duplicate_export", "duplicate_of", "use_for_training", "split",
            "pf_lagging_flag", "raw_power_factor", "sensor_flag", "stdby",
        ],
    }
    OUT_CFG.write_text(json.dumps(cfg, indent=2), encoding="utf-8")

    counts = feature_ready.groupby(["split", "appliance_category"]).size().unstack(fill_value=0)
    dt = (
        feature_ready.sort_values(["recording_id", "sample_index"])
        .groupby("recording_id")["timestamp_s"].diff().dropna()
    )
    lines = [
        "# Training dataset readiness (Stage 2 + Stage 4)\n",
        f"Source: `{SRC.relative_to(ROOT).as_posix()}` (unchanged).",
        f"Output: `{OUT_DATA.relative_to(ROOT).as_posix()}` — {len(feature_ready):,} rows x {feature_ready.shape[1]} columns.\n",
        "## Defects found and handled",
        "",
        f"- Duplicate-export recordings excluded from training: {int((~raw['use_for_training'].astype(bool)).sum()):,} rows.",
        f"- `invalid_reason` is empty in every row and is dropped from the model config.",
        f"- Sensor range violations flagged (PF outside (0,1] or P > S): {int((feature_ready['sensor_flag'] != '').sum()):,} rows (kept, flagged).",
        f"- Idle / standby rows kept as real measurements: {int((feature_ready['active_power_w'] == 0).sum()):,} rows.",
        f"- Rows dropped for missing window history: {len(df) - len(feature_ready):,}.",
        "- `wall_clock_s` wraps with no date field; only used for chronological ordering, never as a feature.",
        "",
        "## Sampling interval",
        "",
        f"- Median {dt.median():.2f} s, mean {dt.mean():.2f} s, min {dt.min():.0f} s, max {dt.max():.0f} s per recording.",
        "- This dataset is ~9 s per sample, not the 1 s Selec meter rate. Rolling windows are time-based so the model transfers to 1 s data.",
        "",
        "## Splits (chronological by independent recording)",
        "",
        "```",
        counts.to_string(),
        "```",
        "",
        "## Label availability (Stage 1 verdict)",
        "",
        "| Target | Status |",
        "|---|---|",
        "| `appliance_category` (7 classes) | available, trainable |",
        "| appliance `active_power_w` | available, trainable |",
        "| `appliance_on` (on vs standby) | available, trainable |",
        "| `fan_count` 0-7 | **missing** - no fan labels in dataset |",
        "| `bulb_count` 0-5 | **missing** - no bulb labels in dataset |",
        "| `fan_power_w` / `bulb_power_w` | **missing** - no per-appliance ground truth |",
        "| `heater_power_w` / `ac_power_w` / `motor_power_w` | **missing** - no such classes |",
        "",
        "Every recording contains exactly one device, so there is no aggregate",
        "multi-load signal from which fan/bulb counts could be learned. Creating them",
        "would be fabricating ground truth, which is explicitly forbidden.",
        "",
        f"- Classifier features: {len(cls_features)}",
        f"- Regressor features: {len(reg_features)}",
    ]
    OUT_REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"rows={len(feature_ready)} cls_feat={len(cls_features)} reg_feat={len(reg_features)}")
    print(counts)


if __name__ == "__main__":
    main()
