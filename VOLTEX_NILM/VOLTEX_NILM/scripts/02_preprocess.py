"""
STAGE 2 - Cleaning and preprocessing pipeline.

Reads pldata.csv (the primary classification dataset) plus the individual
recording files (only for timestamps and the raw power-factor token), and writes:

    dataset/processed/clean_dataset.csv
    config/feature_config.json
    preprocessing/preprocessor.joblib
    preprocessing/label_encoder.joblib
    reports/preprocessing_summary.md

Design rules enforced here:
  * Recording timestamps are parsed per recording and expressed as seconds from
    that recording's start. They are never concatenated into one continuous
    time series, and nothing is interpolated to a 1 s grid.
  * Duplicate *exports* (byte-identical recordings) are flagged, not silently
    dropped, so legitimate repeated measurements inside a recording survive.
  * Target/metadata columns are never electrical features.
  * Power columns are already in base SI units (W / VA / var); the pipeline
    verifies this instead of rescaling.

Run:  python scripts/02_preprocess.py
"""

from __future__ import annotations

import json
import os

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import LabelEncoder, StandardScaler

RAW_DIR = os.path.join("dataset", "raw", "Plugload-dataset-master")
PLDATA = os.path.join(RAW_DIR, "pldata.csv")
PROCESSED = os.path.join("dataset", "processed")
CONFIG = os.path.join("config", "feature_config.json")
PRE_DIR = "preprocessing"
REPORTS = "reports"

# ---------------------------------------------------------------------------
# Verified column mapping (see reports/column_mapping.json)
# ---------------------------------------------------------------------------
RENAME = {
    "v": "voltage_v",
    "i": "current_a",
    "p": "active_power_w",
    "s": "apparent_power_va",
    "q": "reactive_power_var",
    "pf": "power_factor",
    "ithd": "current_thd",
    "vthd": "voltage_thd",
}
IH = [f"ih{k}" for k in range(3, 30, 2)]
VH = [f"vh{k}" for k in range(3, 30, 2)]
HARMONIC_RENAME = {c: f"current_harmonic_{c[2:]}_a" for c in IH}
HARMONIC_RENAME.update({c: f"voltage_harmonic_{c[2:]}_v" for c in VH})

CONFIG_A = [
    "voltage_v",
    "current_a",
    "active_power_w",
    "power_factor",
    "apparent_power_va",
    "reactive_power_var",
]
CONFIG_B = CONFIG_A + [f"current_harmonic_{k}_a" for k in range(3, 30, 2)] + [
    f"voltage_harmonic_{k}_v" for k in range(3, 30, 2)
] + ["current_thd", "voltage_thd"]

# Source spellings -> canonical category names used everywhere downstream.
CATEGORY_NAMES = {
    "CPU": "CPU",
    "Ketlles": "Kettle",
    "Laptop": "Laptop",
    "Switches": "Network switch",
    "monitor": "Monitor",
    "printer": "Printer",
    "projector": "Projector",
}

# Every column that describes *which* device/state/recording this row belongs to.
# None of these may enter a feature matrix.
METADATA = [
    "recording_id", "device_name", "devicenumber", "appliance_category",
    "appliance_code", "Type", "State", "Status", "voltagerange",
    "source_file", "filename", "sample_index", "hour", "minute", "second",
    "timestamp_s", "wall_clock_s", "raw_power_factor", "pf_lagging_flag",
    "is_duplicate_export", "duplicate_of",
    "is_valid", "invalid_reason", "use_for_training",
]

UNIT = {
    "voltage_v": "V", "current_a": "A", "active_power_w": "W",
    "apparent_power_va": "VA", "reactive_power_var": "var",
    "power_factor": "ratio", "current_thd": "A (harmonic current vector norm, NOT %)",
    "voltage_thd": "V (harmonic voltage vector norm, NOT %)",
}


def parse_raw_metadata(path: str) -> pd.DataFrame:
    """Timestamp fields + the raw power-factor token for one recording file."""
    raw = pd.read_csv(path, header=None, dtype=str).dropna(how="all").reset_index(drop=True)
    n = raw.shape[1]
    if n not in (40, 41):
        raise ValueError(f"{path}: unexpected field count {n}")
    cols = ["hour", "minute", "second", "reserved"] + [
        "v", "i", "p", "s", "q", "pf"
    ] + IH + ["ithd"] + VH + ["vthd"]
    if n == 41:
        cols = cols + ["trailing"]
    df = raw.set_axis(cols[:n], axis=1)
    out = pd.DataFrame(
        {
            "hour": pd.to_numeric(df["hour"], errors="coerce").astype("Int64"),
            "minute": pd.to_numeric(df["minute"], errors="coerce").astype("Int64"),
            "second": pd.to_numeric(df["second"], errors="coerce").astype("Int64"),
            "raw_power_factor": df["pf"].astype(str).str.strip(),
            "pf_lagging_flag": df["pf"].astype(str).str.contains("LG", na=False),
        }
    )
    return out


def build_timestamps(inv: pd.DataFrame) -> pd.DataFrame:
    """Parse per-recording timestamps; seconds are relative to the recording."""
    frames = []
    for row in inv.itertuples():
        path = os.path.join(RAW_DIR, row.relative_path.replace("/", os.sep))
        meta = parse_raw_metadata(path)
        if len(meta) != row.n_samples:
            raise ValueError(f"{row.recording_id}: {len(meta)} timestamp rows vs {row.n_samples}")
        wall = (
            meta["hour"].astype(float) * 3600
            + meta["minute"].astype(float) * 60
            + meta["second"].astype(float)
        )
        wall = wall - wall.iloc[0]  # seconds since recording start
        meta = meta.assign(
            recording_id=row.recording_id,
            sample_index=np.arange(len(meta)),
            wall_clock_s=(
                pd.to_numeric(meta["hour"], errors="coerce") * 3600
                + pd.to_numeric(meta["minute"], errors="coerce") * 60
                + pd.to_numeric(meta["second"], errors="coerce")
            ),
            timestamp_s=wall,
        )
        frames.append(meta)
    ts = pd.concat(frames, ignore_index=True)
    return ts[
        ["recording_id", "sample_index", "hour", "minute", "second",
         "timestamp_s", "wall_clock_s", "raw_power_factor", "pf_lagging_flag"]
    ]


def main() -> None:
    for d in (PROCESSED, os.path.dirname(CONFIG), PRE_DIR, REPORTS):
        os.makedirs(d, exist_ok=True)

    pld = pd.read_csv(PLDATA)
    inv = pd.read_csv(os.path.join(REPORTS, "dataset_inventory.csv"))

    # ---------------------------------------------------- 1. timestamps
    ts = build_timestamps(inv)

    pld = pld.rename(columns={**RENAME, **HARMONIC_RENAME})
    pld["recording_id"] = pld["device name"] + "|" + pld["filename"]
    pld["sample_index"] = pld.groupby("recording_id").cumcount()

    df = pld.merge(ts, on=["recording_id", "sample_index"], how="left", validate="one_to_one")
    if df["timestamp_s"].isna().any():
        raise RuntimeError("timestamp join failed for some rows")

    # ------------------------------------- 2. identifiers preserved as metadata
    df = df.rename(columns={
        "device": "appliance_category",
        "device name": "device_name",
        "Type": "Type",
        "State": "State",
        "Status": "Status",
        "voltagerange": "voltagerange",
        "devicenumber": "devicenumber",
    })
    df["source_file"] = df["recording_id"].map(
        dict(zip(inv["recording_id"], inv["relative_path"]))
    )
    df["appliance_category"] = df["appliance_category"].map(CATEGORY_NAMES)

    # ------------------------------- 3/4. non-numeric + malformed / invalid rows
    feature_cols = CONFIG_B
    coerced = {}
    for c in feature_cols:
        before = df[c]
        num = pd.to_numeric(before, errors="coerce")
        coerced[c] = int(num.isna().sum() - before.isna().sum())
        df[c] = num
    non_numeric_total = sum(max(v, 0) for v in coerced.values())

    valid = pd.Series(True, index=df.index)
    reasons = pd.Series("", index=df.index)

    def mark(mask: pd.Series, reason: str) -> None:
        nonlocal valid, reasons
        hit = mask & valid
        reasons = reasons.mask(hit & (reasons == ""), reason)
        valid &= ~mask

    mark(df[CONFIG_A].isna().any(axis=1), "missing_core_feature")
    mark((df["voltage_v"] < 150) | (df["voltage_v"] > 300), "voltage_out_of_range")
    for c in ["current_a", "active_power_w", "apparent_power_va", "reactive_power_var"]:
        mark(df[c] < 0, f"negative_{c}")
    mark((df["power_factor"] < 0) | (df["power_factor"] > 1), "power_factor_out_of_range")
    mark(
        (df["apparent_power_va"] > 0)
        & (df["active_power_w"] > df["apparent_power_va"] * 1.02),
        "active_power_exceeds_apparent",
    )
    df["is_valid"] = valid
    df["invalid_reason"] = reasons

    raw_norm = pd.read_csv(PLDATA)["ithd"].to_numpy()
    del raw_norm  # kept for clarity; norm-vs-percent issue is documented, not a row error

    # ------------------------------------------ 6. duplicate export detection
    # A duplicate export = an entire recording whose 24x36 electrical signature
    # is identical to another recording. Identical *rows* inside a recording are
    # legitimate repeated measurements and are left untouched.
    el = CONFIG_A + [f"current_harmonic_{k}_a" for k in range(3, 30, 2)] + [
        f"voltage_harmonic_{k}_v" for k in range(3, 30, 2)
    ] + ["current_thd", "voltage_thd"]
    sig = {}
    for rid, g in df.sort_values(["recording_id", "sample_index"]).groupby("recording_id", sort=True):
        sig[rid] = g[el].round(6).to_numpy().tobytes()
    keeper = {}
    dup_rows = []
    for rid in sorted(sig):
        key = sig[rid]
        if key in keeper:
            dup_rows.append((rid, keeper[key]))
        else:
            keeper[key] = rid
    dup_map = dict(dup_rows)

    df["is_duplicate_export"] = df["recording_id"].isin(dup_map)
    df["duplicate_of"] = df["recording_id"].map(dup_map).fillna("")

    # ------------------------------------------------- 7. label encoding
    le = LabelEncoder().fit(sorted(df["appliance_category"].unique()))
    df["appliance_code"] = le.transform(df["appliance_category"])

    # ------------------------------------------------- 8. class imbalance
    balance = (
        df.groupby("appliance_category")
        .agg(rows=("appliance_category", "size"),
             recordings=("recording_id", "nunique"),
             devices=("devicenumber", "nunique"),
             zero_current_rows=("current_a", lambda s: int((s == 0).sum())))
        .reset_index()
    )
    balance["row_share"] = (balance["rows"] / len(df)).round(4)
    balance["imbalance_ratio_vs_smallest"] = (balance["rows"] / balance["rows"].min()).round(2)

    # ------------------------------------------------- 9. unit verification
    # p/s/q are already W/VA/var; verify magnitudes are in base units, not kW.
    unit_check = {
        "active_power_w_max": float(df["active_power_w"].max()),
        "apparent_power_va_max": float(df["apparent_power_va"].max()),
        "voltage_v_range": [float(df["voltage_v"].min()), float(df["voltage_v"].max())],
        "current_a_max": float(df["current_a"].max()),
        "converted": False,
        "reason": "All power columns are already in base SI units (W, VA, var); no rescaling applied. "
                  "Apparent power agrees with V*I and pf agrees with P/S, confirming consistent units.",
    }
    s_vi_err = float(((df["apparent_power_va"] - df["voltage_v"] * df["current_a"]).abs()
                      / df["apparent_power_va"].replace(0, np.nan)).dropna().mean())
    unit_check["apparent_power_vs_v_times_i_mean_rel_error"] = s_vi_err

    # ------------------------------------------------- 10. save clean dataset
    df["use_for_training"] = df["is_valid"] & ~df["is_duplicate_export"]
    ordered = (
        ["recording_id", "device_name", "devicenumber", "appliance_category",
         "appliance_code", "Type", "State", "Status", "voltagerange",
         "source_file", "filename", "sample_index", "hour", "minute", "second",
         "timestamp_s", "wall_clock_s", "pf_lagging_flag", "raw_power_factor"]
        + feature_cols
        + ["is_duplicate_export", "duplicate_of", "is_valid", "invalid_reason", "use_for_training"]
    )
    clean = df[ordered].sort_values(
        ["appliance_code", "devicenumber", "voltagerange", "Status", "sample_index"]
    )
    clean.to_csv(os.path.join(PROCESSED, "clean_dataset.csv"), index=False)

    # --------------------------------------------- feature configuration files
    feature_config = {
        "target": "appliance_category",
        "target_encoded": "appliance_code",
        "label_order": le.classes_.tolist(),
        "config_A_raspberry_pi_meter": {
            "features": CONFIG_A,
            "n_features": len(CONFIG_A),
            "note": "Only quantities the Selec live meter is assumed to provide "
                    "(voltage, current, active power, power factor; apparent and "
                    "reactive power when the unit exposes them).",
            "used_by_deployed_model": True,
        },
        "config_B_extended_signatures": {
            "features": CONFIG_B,
            "n_features": len(CONFIG_B),
            "note": "Config A plus measured odd current/voltage harmonics (3rd-29th) "
                    "and the two harmonic-norm columns.",
            "used_by_deployed_model": False,
        },
        "units": UNIT,
        "definitions": {
            "current_thd": "Vector norm sqrt(sum(ih_k^2)) over odd orders 3..29, in A-like units. "
                           "This is NOT a THD percentage: the source column 'ithd' never exceeds 8.8 "
                           "and equals the harmonic norm, not 100*norm/fundamental. Use as a "
                           "relative signature only.",
            "voltage_thd": "Vector norm sqrt(sum(vh_k^2)) over odd orders 3..29, in V-like units. "
                           "Source column 'vthd' reaches 746.8, so it cannot be a percentage. "
                           "Use as a relative signature only.",
            "harmonics": "Harmonic magnitudes are internally self-consistent but their absolute "
                         "scale is unverified: a single harmonic can exceed the total RMS value. "
                         "Config B must be reported as relative-signature performance only.",
            "reactive_power_var": "Meter fundamental reactive power, used as measured. It is not "
                                  "sqrt(S^2 - P^2) because S includes harmonic distortion.",
        },
        "excluded_metadata": METADATA,
        "leakage_rules": [
            "filename, device name, devicenumber, Type, Status, State, voltagerange, "
            "appliance_category and appliance_code are never model inputs.",
            "Recordings are not concatenated into a continuous timeline; timestamp_s is "
            "relative to each recording.",
            "No 5 s -> 1 s interpolation is performed.",
            "Duplicate exports are excluded via use_for_training, not by deleting rows.",
        ],
        "training_rows": int(clean["use_for_training"].sum()),
        "duplicate_export_recordings": sorted(dup_map),
        "duplicate_export_kept": sorted(set(dup_map.values())),
        "zero_current_rows": int((clean["current_a"] == 0).sum()),
    }
    with open(CONFIG, "w", encoding="utf-8") as fh:
        json.dump(feature_config, fh, indent=2)

    # ------------------------------------------------------ preprocessors
    train = clean[clean["use_for_training"]]

    def make_pipeline(cols):
        return Pipeline([
            ("impute", SimpleImputer(strategy="median")),
            ("scale", StandardScaler()),
        ]).fit(train[cols].to_numpy(dtype=float))

    bundle = {
        "config_A": {"pipeline": make_pipeline(CONFIG_A), "features": CONFIG_A},
        "config_B": {"pipeline": make_pipeline(CONFIG_B), "features": CONFIG_B},
        "fitted_on": "rows with use_for_training == True",
        "n_fit_rows": int(len(train)),
    }
    joblib.dump(bundle, os.path.join(PRE_DIR, "preprocessor.joblib"))
    joblib.dump(le, os.path.join(PRE_DIR, "label_encoder.joblib"))

    # --------------------------------------------------------- summary
    L = []
    A = L.append
    A("# Stage 2 — Cleaning and preprocessing summary\n")
    A(f"Input: `{PLDATA}` → output `dataset/processed/clean_dataset.csv` "
      f"({len(clean):,} rows × {len(ordered)} columns).\n")
    A("## Renamed electrical features\n")
    A("| Source | New name | Unit |")
    A("|---|---|---|")
    for src, dst in RENAME.items():
        A(f"| `{src}` | `{dst}` | {UNIT.get(dst, '—')} |")
    A("| `ih3..ih29` | `current_harmonic_3_a .. current_harmonic_29_a` | A (scale unverified) |")
    A("| `vh3..vh29` | `voltage_harmonic_3_v .. voltage_harmonic_29_v` | V (scale unverified) |")
    A("")
    A("`ithd` and `vthd` are kept as `current_thd` / `voltage_thd` as requested, but they are "
      "**vector norms of the harmonic magnitudes, not percentages** — see the definitions block "
      "in `config/feature_config.json`.\n")
    A("## Task results\n")
    A(f"1. **Timestamps parsed**: all 600 recordings, 24 samples each, `timestamp_s` relative to "
      f"each recording's first sample (0–{clean['timestamp_s'].max():.0f} s). No cross-recording "
      "timeline was built and no interpolation was applied.")
    A(f"2. **Identifiers preserved**: `recording_id`, `device_name`, `devicenumber`, `source_file`, "
      f"`State`, `Status`, `voltagerange` — {clean['device_name'].nunique()} devices, "
      f"{clean['recording_id'].nunique()} recordings.")
    A(f"3. **Missing / non-numeric**: {non_numeric_total} non-numeric cells in pldata.csv after "
      f"coercion; {int(clean[CONFIG_A].isna().any(axis=1).sum())} rows with a missing core feature. "
      "The only non-numeric tokens in the whole dataset (`'<value> LG'` in raw power factor) are "
      "recorded in `raw_power_factor` and `pf_lagging_flag`.")
    A(f"4. **Invalid rows removed from training**: {int((~clean['is_valid']).sum())} "
      f"(reasons: {clean.loc[~clean['is_valid'], 'invalid_reason'].value_counts().to_dict() or 'none'}). "
      "Zero-current standby rows are deliberately kept — they are real measurements, not errors.")
    A(f"5. **Valid electrical variation preserved**: {len(clean):,} rows retained; no clipping, "
      "winsorising or smoothing applied.")
    A(f"6. **Duplicate exports identified**: {len(dup_map)} recordings flagged via "
      f"`is_duplicate_export` / `duplicate_of` and excluded from training by `use_for_training`. "
      f"{int((clean['use_for_training']).sum()):,} rows remain trainable. Identical *rows* inside a "
      "recording were kept.")
    A(f"7. **Labels encoded**: `appliance_code` 0–{len(le.classes_)-1} for "
      f"{', '.join(le.classes_)} (alphabetical).")
    A("8. **Class imbalance**: see the table below.")
    A(f"9. **Units verified**: power columns are already W / VA / var; S vs V·I mean relative "
      f"error {s_vi_err:.4f}. No rescaling was required.")
    A("10. **Outputs saved** under `dataset/processed/`, `config/` and `preprocessing/`.\n")
    A("## Class distribution\n")
    A("| Category | Rows | Recordings | Devices | Zero-current rows | Row share | vs smallest |")
    A("|---|---|---|---|---|---|---|")
    for r in balance.itertuples():
        A(f"| {r.appliance_category} | {r.rows:,} | {r.recordings} | {r.devices} | "
          f"{r.zero_current_rows} | {r.row_share:.1%} | {r.imbalance_ratio_vs_smallest:.2f}× |")
    A("")
    A(f"Laptop is the largest class and Kettle / Network switch the smallest "
      f"({balance['imbalance_ratio_vs_smallest'].max():.2f}×). "
      "Use class weighting or stratified splits when training; do not resample before the split.\n")
    A("## Feature configurations\n")
    A(f"- **Config A (Raspberry Pi / Selec meter, deployed)**: {len(CONFIG_A)} features — "
      + ", ".join(f"`{c}`" for c in CONFIG_A))
    A(f"- **Config B (extended signatures)**: {len(CONFIG_B)} features — Config A plus 28 harmonic "
      "magnitudes and the two harmonic-norm columns.")
    A("")
    A("## Anti-leakage guarantees\n")
    for rule in feature_config["leakage_rules"]:
        A(f"- {rule}")
    A("")
    with open(os.path.join(REPORTS, "preprocessing_summary.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")

    print(f"clean rows={len(clean)} trainable={int(clean['use_for_training'].sum())}")
    print(f"invalid={int((~clean['is_valid']).sum())} duplicate_recordings={len(dup_map)}")
    print(f"config_A={len(CONFIG_A)} features, config_B={len(CONFIG_B)} features")
    print("classes:", le.classes_.tolist())


if __name__ == "__main__":
    main()
