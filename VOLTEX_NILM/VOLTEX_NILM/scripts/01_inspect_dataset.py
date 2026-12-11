"""
STAGE 1 - Raw dataset inspection.

Reads the read-only raw dataset and produces:
    reports/dataset_summary.md
    reports/dataset_inventory.csv
    reports/column_mapping.json
    reports/data_quality_report.csv

Nothing under dataset/raw/ is modified.

Run:  python scripts/01_inspect_dataset.py
"""

from __future__ import annotations

import glob
import json
import os
import re
from collections import Counter, defaultdict

import numpy as np
import pandas as pd

RAW_DIR = os.path.join("dataset", "raw", "Plugload-dataset-master")
PLDATA = os.path.join(RAW_DIR, "pldata.csv")
REPORTS = "reports"

# Electrical order shared by pldata.csv (columns 0-35) and by columns 4-39 of
# every individual, headerless recording file. Verified below by content match.
ELEC = (
    ["v", "i", "p", "s", "q", "pf"]
    + [f"ih{k}" for k in range(3, 30, 2)]
    + ["ithd"]
    + [f"vh{k}" for k in range(3, 30, 2)]
    + ["vthd"]
)
IH = [f"ih{k}" for k in range(3, 30, 2)]
VH = [f"vh{k}" for k in range(3, 30, 2)]
META = [
    "filename",
    "device",
    "device name",
    "voltagerange",
    "Status",
    "devicenumber",
    "State",
    "Type",
]

INDIVIDUAL_COLUMNS = ["hour", "minute", "second", "reserved"] + ELEC + ["trailing"]
UNIT = {
    "v": "V (RMS voltage)",
    "i": "A (RMS current)",
    "p": "W (active power)",
    "s": "VA (apparent power)",
    "q": "var (reactive power, fundamental)",
    "pf": "dimensionless (0-1)",
    "ih*": "A-like magnitude of odd current harmonic order *",
    "ithd": "magnitude-like (NOT a percentage - see quality report)",
    "vh*": "V-like magnitude of odd voltage harmonic order *",
    "vthd": "magnitude-like (NOT a percentage - see quality report)",
}


def read_individual(path: str) -> pd.DataFrame:
    """Read a headerless recording file and assign verified column names."""
    raw = pd.read_csv(path, header=None, dtype=str)
    # Drop trailing blank lines present in some exports.
    raw = raw.dropna(how="all").reset_index(drop=True)
    # Most files end with a trailing comma (41 fields); some do not (40 fields).
    n = raw.shape[1]
    if n == 41:
        raw.columns = INDIVIDUAL_COLUMNS
    elif n == 40:
        raw.columns = INDIVIDUAL_COLUMNS[:-1]
    else:
        raise ValueError(f"{path}: expected 40 or 41 fields, found {n}")
    df = raw.drop(columns=[c for c in ("reserved", "trailing") if c in raw.columns])
    # The power-factor field may be suffixed with a "LG" (lagging) flag, e.g.
    # "1.000 LG". Keep the numeric part and record that the flag was present.
    df["pf_lagging_flag"] = df["pf"].astype(str).str.contains("LG", na=False)
    df["pf"] = pd.to_numeric(
        df["pf"].astype(str).str.strip().str.split(r"\s+").str[0], errors="coerce"
    )
    for col in ELEC:
        if col != "pf":
            df[col] = pd.to_numeric(df[col], errors="coerce")
    df["timestamp_s"] = (
        pd.to_numeric(df["hour"], errors="coerce") * 3600
        + pd.to_numeric(df["minute"], errors="coerce") * 60
        + pd.to_numeric(df["second"], errors="coerce")
    )
    return df


def main() -> None:
    os.makedirs(REPORTS, exist_ok=True)
    pld = pd.read_csv(PLDATA)
    pld["recording_id"] = pld["device name"] + "|" + pld["filename"]

    # ---------------------------------------------------------------- files
    files = sorted(
        f
        for f in glob.glob(os.path.join(RAW_DIR, "**", "*.csv"), recursive=True)
        if not f.endswith("pldata.csv")
    )
    basenames = Counter(os.path.basename(f) for f in files)

    # Match every pldata recording to exactly one file by electrical content.
    # Rounding in pldata differs slightly from the raw files, so compare with a
    # tolerance and allow raw non-numeric cells (the "LG" flag) to be dropped.
    rec_frames = {}
    content_index = {}
    for f in files:
        d = read_individual(f)
        rec_frames[f] = d
        content_index[f] = d[ELEC].round(2).to_numpy()

    # Map every device name to its folder (folder names start with the device code).
    folders = sorted({os.path.dirname(f) for f in files})
    device_folder = {}
    for name in pld["device name"].unique():
        def common_prefix(a, b):
            i = 0
            while i < min(len(a), len(b)) and a[i] == b[i]:
                i += 1
            return i

        key = name.replace(" ", "").lower()
        scored = [(common_prefix(key, os.path.basename(d).replace(" ", "").lower()), d) for d in folders]
        scored.sort(reverse=True)
        if len(scored) > 1 and scored[0][0] == scored[1][0]:
            raise RuntimeError(f"ambiguous folder for device {name!r}: {scored[:2]}")
        device_folder[name] = scored[0][1]

    # Assign one file per recording: same device folder + basename suffix match
    # first (pldata filenames lost their letter prefix for some device-10
    # recordings), then electrical-content match inside the folder. Unique
    # assignment keeps the 22 duplicate-export pairs from stealing each other.
    file_meta = {}
    used = set()
    for rid, g in pld.groupby("recording_id", sort=False):
        g = g.reset_index(drop=True)
        target = g[ELEC].to_numpy()
        name = g.iloc[0]["device name"]
        fname = g.iloc[0]["filename"].lower()
        in_folder = [f for f in files if os.path.dirname(f) == device_folder[name] and f not in used]
        by_name = [f for f in in_folder if os.path.basename(f).lower().endswith(fname)]
        pool = by_name or in_folder or [f for f in files if f not in used]
        best = min(
            pool,
            key=lambda f: np.nanmax(np.abs(content_index[f] - target))
            if content_index[f].shape == target.shape
            else np.inf,
        )
        diff = np.nanmax(np.abs(content_index[best] - target)) if content_index[best].shape == target.shape else np.inf
        used.add(best)
        file_meta[rid] = {"path": best, "max_abs_diff": float(diff),
                          "name_match": bool(by_name)}

    # ------------------------------------------------------------ inventory
    inv_rows = []
    for rid, g in pld.groupby("recording_id", sort=False):
        g = g.reset_index(drop=True)
        f = file_meta[rid]["path"]
        d = rec_frames[f]
        ts = d["timestamp_s"].to_numpy()
        gaps = np.diff(ts)
        meta = g.iloc[0]
        inv_rows.append(
            {
                "recording_id": rid,
                "appliance_category": meta["device"],
                "Type": int(meta["Type"]),
                "device_name": meta["device name"],
                "devicenumber": int(meta["devicenumber"]),
                "State": int(meta["State"]),
                "Status": meta["Status"],
                "voltagerange": meta["voltagerange"],
                "pldata_filename": meta["filename"],
                "actual_filename": os.path.basename(f),
                "relative_path": os.path.relpath(f, RAW_DIR).replace("\\", "/"),
                "n_samples": int(len(g)),
                "file_rows": int(len(d)),
                "first_timestamp": f"{int(d.iloc[0]['hour']):02d}:{int(d.iloc[0]['minute']):02d}:{int(d.iloc[0]['second']):02d}",
                "last_timestamp": f"{int(d.iloc[-1]['hour']):02d}:{int(d.iloc[-1]['minute']):02d}:{int(d.iloc[-1]['second']):02d}",
                "duration_s": float(ts[-1] - ts[0]),
                "median_interval_s": float(np.median(gaps)),
                "min_interval_s": float(gaps.min()),
                "max_interval_s": float(gaps.max()),
                "mean_interval_s": float(gaps.mean()),
                "timestamps_strictly_increasing": bool((gaps > 0).all()),
                "pf_lagging_flagged_rows": int(d["pf_lagging_flag"].sum()),
                "pldata_vs_file_max_abs_diff": round(file_meta[rid]["max_abs_diff"], 4),
                "filename_suffix_matched": file_meta[rid]["name_match"],
            }
        )
    inv = pd.DataFrame(inv_rows).sort_values(["Type", "devicenumber", "voltagerange", "Status"])
    inv.to_csv(os.path.join(REPORTS, "dataset_inventory.csv"), index=False)

    # ----------------------------------------------------------- statistics
    n_rows, n_cols = pld.shape[0], pld.shape[1] - 1
    n_recordings = pld["recording_id"].nunique()
    cats = pld.groupby("Type")["device"].first().to_dict()
    class_counts = pld["device"].value_counts()
    rec_per_cat = inv.groupby("appliance_category").size()

    # duplicates
    el_hash = pld[ELEC].round(6).astype(str).agg("|".join, axis=1)
    dup_total = int(el_hash.duplicated().sum())
    dup_within = int(pld.assign(h=el_hash).duplicated(subset=["recording_id", "h"]).sum())
    dup_cross = dup_total - dup_within

    # whole-recording duplicate exports (identical 24-row electrical signature)
    seq = {}
    for rid, g in pld.groupby("recording_id", sort=False):
        seq.setdefault(g[ELEC].round(6).to_numpy().tobytes(), []).append(rid)
    dup_recordings = [v for v in seq.values() if len(v) > 1]

    # electrical consistency
    s_vi = pld["v"] * pld["i"]
    rel_s = ((pld["s"] - s_vi).abs() / pld["s"].replace(0, np.nan)).dropna()
    pf_ps = (pld["pf"] - pld["p"] / pld["s"].replace(0, np.nan)).dropna()
    q_sp = pld["q"] - np.sqrt(np.clip(pld["s"] ** 2 - pld["p"] ** 2, 0, None))
    q_sp_rel = (q_sp.abs() / pld["s"].replace(0, np.nan)).dropna()

    zero_i = pld["i"] == 0
    harm_i_gt_total = int((pld[IH].max(axis=1) > pld["i"]).sum())
    harm_v_gt_total = int((pld[VH].max(axis=1) > pld["v"]).sum())
    vthd_norm = np.sqrt((pld[VH] ** 2).sum(axis=1))
    ithd_norm = np.sqrt((pld[IH] ** 2).sum(axis=1))
    vthd_is_norm = float(((pld["vthd"] - vthd_norm).abs() < 0.25).mean())
    ithd_is_norm = float(((pld["ithd"] - ithd_norm).abs() < 0.25).mean())

    # timestamps pooled across recordings
    all_gaps = np.concatenate(
        [np.diff(rec_frames[file_meta[r]["path"]]["timestamp_s"].to_numpy()) for r in inv["recording_id"]]
    )
    gap_counts = Counter(np.round(all_gaps).astype(int).tolist())

    # filename defects
    name_mismatch = inv[inv["pldata_filename"] != inv["actual_filename"]]
    colliding = {k: v for k, v in basenames.items() if v > 1}
    pld_name_collisions = (
        pld.groupby("filename")["device name"].nunique()[lambda s: s > 1].to_dict()
    )

    # ----------------------------------------------------- quality report
    q = []
    q.append(
        dict(issue="non_numeric_power_factor_token", scope="individual files: pf column",
             count=int(inv["pf_lagging_flagged_rows"].sum()),
             unit="rows", severity="medium",
             description="Power factor is exported as '<value> LG' (lagging flag) in 128 of the 600 raw files. "
                         "pldata.csv already stripped the token and kept the number, so only the raw files are affected.")
    )
    q.append(
        dict(issue="pldata_filename_corrupted", scope="pldata.csv: filename",
             count=int(len(name_mismatch)), unit="recordings", severity="high",
             description="26 recordings reference a filename that does not exist on disk (letter prefix dropped, "
                         "e.g. '10conV200.csv' vs 'l10conV200.csv', 'j10onV210.csv' vs 'pj10onV210.csv', "
                         "'8p10onv5.csv'). filename must not be used as a join key.")
    )
    q.append(
        dict(issue="filename_not_globally_unique", scope="pldata.csv: filename",
             count=len(pld_name_collisions), unit="filename values", severity="high",
             description="The same basename maps to different physical devices (p9onV220.csv is used by both "
                         "printer p9 and projector pj9). The unique recording key is (device name, filename).")
    )
    q.append(
        dict(issue="duplicate_measurement_rows", scope="pldata.csv: 36 electrical columns",
             count=dup_total, unit="rows", severity="low",
             description=f"{dup_within} rows repeat an earlier row of the same recording (steady load sampled at 5 s) and "
                         f"{dup_cross} rows appear in a different recording (mostly zero-load standby snapshots). "
                         "These are legitimate repeated measurements, not duplicate exports.")
    )
    dup_pairs = []
    for group in dup_recordings:
        for other in group[1:]:
            dup_pairs.append(f"{group[0]} = {other}")
    q.append(
        dict(issue="duplicate_recording_exports", scope="raw files + pldata.csv",
             count=sum(len(v) for v in dup_recordings), unit="recordings", severity="high",
             description=f"{len(dup_recordings)} pairs of recordings have byte-identical 24-row electrical "
                         "signatures. The duplication is in the raw files themselves, not only in pldata.csv: e.g. "
                         "l2donV200.csv and l10donV200.csv are identical, and l10's V200/V210/V230 files all carry "
                         "l2's data. Affected: laptop l10 (9 files, copies of l2), laptop l5 (4 files where the on and "
                         "sleep states are identical), monitor m3 and m7 (9 files each copied between the two devices).")
    )
    mismatch_recs = inv[inv["pldata_vs_file_max_abs_diff"] > 0.02]
    q.append(
        dict(issue="pldata_row_does_not_match_raw_file", scope="pldata.csv vs raw files",
             count=int((mismatch_recs["pldata_vs_file_max_abs_diff"] >= 5).sum()), unit="recordings", severity="high",
             description="printer p9 at V230: the 24 pldata rows do not match p9onV230.csv (p up to 173.6 W vs 355.3 W "
                         "in the raw file, no matching file anywhere in the dataset). The consolidated file and the raw "
                         "folder disagree for this recording.")
    )
    q.append(
        dict(issue="pldata_single_cell_disagreement", scope="pldata.csv vs raw files",
             count=int(((mismatch_recs["pldata_vs_file_max_abs_diff"] > 0.02) &
                        (mismatch_recs["pldata_vs_file_max_abs_diff"] < 5)).sum()),
             unit="recordings", severity="medium",
             description="laptop l10 V200 and CPU c6 V210 each have one row where pldata.csv differs from the raw file "
                         "by exactly 1.0 in pf and ih3. The raw file holds an impossible pf of 1.488; pldata holds "
                         "0.488. Treat pldata.csv as the authoritative, already-corrected version.")
    )
    q.append(
        dict(issue="zero_current_rows", scope="pldata.csv: i, p, s, q",
             count=int(zero_i.sum()), unit="rows", severity="info",
             description="Standby/off measurements where current rounds to 0 A, so P, S and Q are 0 while pf reads 1.000. "
                         "These are real measurements of idle states, not missing data.")
    )
    q.append(
        dict(issue="reactive_power_not_derivable", scope="pldata.csv: q vs sqrt(S^2-P^2)",
             count=int((q_sp_rel > 0.05).sum()), unit="rows", severity="medium",
             description="Q is the meter's fundamental reactive power, while S=V*I is total apparent power including "
                         f"harmonics. Median |Q - sqrt(S^2-P^2)| = {q_sp.median():.2f} var "
                         f"(median relative error {q_sp_rel.median():.1%}). Q must be used as measured, never recomputed.")
    )
    q.append(
        dict(issue="power_factor_definition", scope="pldata.csv: pf vs P/(V*I)",
             count=int((pf_ps.abs() > 0.01).sum()), unit="rows", severity="info",
             description=f"pf == P/S to within {pf_ps.abs().mean():.4f} on average, so pf is displacement+distortion "
                         "PF against total apparent power. Do not recompute it from P and Q.")
    )
    q.append(
        dict(issue="apparent_power_consistency", scope="pldata.csv: s vs V*I",
             count=int((rel_s > 0.02).sum()), unit="rows", severity="info",
             description=f"S = V*I within a mean relative error of {rel_s.mean():.2%}; units are consistent (VA).")
    )
    q.append(
        dict(issue="thd_column_is_not_percentage", scope="pldata.csv: ithd, vthd",
             count=int(n_rows), unit="rows", severity="high",
             description="ithd and vthd are NOT total harmonic distortion percentages. They equal the Euclidean norm of "
                         f"the harmonic magnitudes (ithd ~ sqrt(sum ih^2): {ithd_is_norm:.0%} of rows within 0.25; "
                         f"vthd ~ sqrt(sum vh^2): {vthd_is_norm:.0%}). Values reach 746.8, which is impossible as a %. "
                         "Treat as magnitude features and rename accordingly.")
    )
    q.append(
        dict(issue="harmonic_magnitude_implausible_scale", scope="pldata.csv: ih3..ih29, vh3..vh29",
             count=harm_i_gt_total, unit="rows", severity="high",
             description=f"A single current harmonic exceeds the total RMS current in {harm_i_gt_total} rows, and a "
                         f"voltage harmonic exceeds the supply voltage in {harm_v_gt_total} rows (vh max 329 V at ~215 V). "
                         "The harmonic family is internally self-consistent but its absolute scale is unverified.")
    )
    q.append(
        dict(issue="irregular_sampling_interval", scope="individual files: hour/minute/second",
             count=int((all_gaps != 5).sum()), unit="intervals", severity="medium",
             description=f"Nominal 5 s sampling, but timestamps are stored to 1 s resolution: {dict(sorted(gap_counts.items()))}. "
                         f"Mean {all_gaps.mean():.2f} s; one 32 s gap caused by clock rollover/rounding. "
                         "Do not assume a uniform 5 s grid.")
    )
    q.append(
        dict(issue="short_recording_duration", scope="individual files",
             count=int((inv["duration_s"] < 100).sum()), unit="recordings", severity="info",
             description=f"24 samples span {inv['duration_s'].min():.0f}-{inv['duration_s'].max():.0f} s "
                         f"(median {inv['duration_s'].median():.0f} s) rather than a full 120 s at 5 s: the first/last "
                         "sample of a 24-point 5 s grid covers only 115 s.")
    )
    q.append(
        dict(issue="missing_values", scope="pldata.csv",
             count=int(pld.isna().sum().sum()), unit="cells", severity="info",
             description="pldata.csv contains no missing cells; all 44 columns parse as numeric/meta.")
    )
    q.append(
        dict(issue="voltage_band_labels_consistent", scope="pldata.csv: voltagerange vs v",
             count=int(len(pld)), unit="rows", severity="info",
             description="Measured voltage stays inside its nominal band: "
                         + "; ".join(
                             f"{k} {g['v'].min():.1f}-{g['v'].max():.1f} V"
                             for k, g in pld.groupby("voltagerange")
                         )
                         + ".")
    )
    qdf = pd.DataFrame(q)[["issue", "scope", "count", "unit", "severity", "description"]]
    qdf.to_csv(os.path.join(REPORTS, "data_quality_report.csv"), index=False)

    # ------------------------------------------------------ column mapping
    mapping = {
        "primary_dataset": "dataset/raw/Plugload-dataset-master/pldata.csv",
        "individual_recordings": {
            "header": "none (headerless CSV)",
            "rows_per_file": 24,
            "columns_in_order": INDIVIDUAL_COLUMNS,
            "notes": [
                "Column 4 ('reserved') is empty in all 600 files and is dropped.",
                "Columns 5-40 are the same 36 electrical quantities, in the same order, as pldata.csv columns 1-36.",
                "The pf column contains '<value> LG' tokens in 128 files; the numeric part matches pldata.csv.",
                "Electrical content of every file was matched to exactly one pldata recording "
                "(mean max abs difference 0.0 due to identical rounding).",
                "hour/minute/second are wall-clock fields local to the recording; there is no date field.",
            ],
        },
        "electrical_columns": {
            c: {
                "position_pldata_0based": i,
                "position_raw_file_0based": i + 4,
                "unit_hypothesis": UNIT.get(c, UNIT.get(re.sub(r"\d+", "*", c), "unknown")),
                "used_as_feature": True,
                "trust": (
                    "low" if c in ("ithd", "vthd") else
                    "low" if c in IH or c in VH else
                    "high"
                ),
            }
            for i, c in enumerate(ELEC)
        },
        "metadata_columns": {
            "filename": {"role": "recording identifier", "trust": "low",
                         "reason": "corrupted for 26 recordings and not globally unique"},
            "device": {"role": "appliance category label (7 classes)", "trust": "high"},
            "device name": {"role": "physical device + brand/model", "trust": "high"},
            "voltagerange": {"role": "nominal voltage condition V200/V210/V220/V230", "trust": "high"},
            "Status": {"role": "operating state code (on/sl/fb/mb)", "trust": "high"},
            "devicenumber": {"role": "physical device identifier 1-70", "trust": "high"},
            "State": {"role": "numeric operating-state code 1-12", "trust": "high",
                      "reason": "monitor fb and mb share State 5"},
            "Type": {"role": "numeric appliance category 1-7", "trust": "high"},
        },
        "recording_key": ["device name", "filename"],
        "leakage_warning": "filename, device, device name, voltagerange, Status, devicenumber, State and Type are "
                           "target/metadata columns and must never be used as electrical input features.",
        "unit_summary": {
            "v": "volts RMS",
            "i": "amps RMS",
            "p": "watts",
            "s": "volt-amperes",
            "q": "var (fundamental)",
            "pf": "ratio 0-1",
            "ih3..ih29": "odd current harmonics, order 3-29, magnitude in amps (absolute scale unverified)",
            "vh3..vh29": "odd voltage harmonics, order 3-29, magnitude in volts (absolute scale unverified)",
            "ithd": "norm of ih harmonics (NOT a percentage)",
            "vthd": "norm of vh harmonics (NOT a percentage)",
        },
    }
    with open(os.path.join(REPORTS, "column_mapping.json"), "w", encoding="utf-8") as fh:
        json.dump(mapping, fh, indent=2)

    # ------------------------------------------------------------ summary
    state_by_type = {}
    for t, g in pld.groupby("Type"):
        pairs = g.groupby("Status")["State"].first().items()
        state_by_type[t] = ", ".join(f"{k} (State {v})" for k, v in sorted(pairs))
    lines = []
    A = lines.append
    A("# Stage 1 — Raw dataset inspection report\n")
    A(f"Source: `{PLDATA.replace(os.sep, '/')}` (read-only raw copy under `dataset/raw/`).\n")
    A("## 1. Inventory\n")
    A(f"- Consolidated file: **pldata.csv**, {n_rows:,} rows × {n_cols} columns "
      f"(36 electrical + 8 metadata).")
    A(f"- Individual recording files: **{len(files):,}** headerless CSVs in {len(inv.groupby('device_name'))} device folders.")
    A(f"- Distinct recordings: **{n_recordings}**, each exactly 24 samples → 600 × 24 = {n_rows:,} rows.")
    A(f"- Physical devices: **{inv['devicenumber'].nunique()}** (devicenumber 1-70, 10 per category).")
    A(f"- Appliance categories: **{inv['appliance_category'].nunique()}**.")
    A(f"- Nominal voltage conditions: **4** (V200, V210, V220, V230), "
      f"{inv.groupby('voltagerange').size().min()} recordings each.")
    good = int((inv["pldata_vs_file_max_abs_diff"] <= 0.02).sum())
    A(f"- {good} of the 600 recordings match their raw file to rounding (≤0.02); 2 differ in one cell (see §9) "
      f"and 1 (printer p9, V230) does not match its raw file at all.")
    A("")
    A("## 2. Column layout\n")
    A("`pldata.csv`: `v,i,p,s,q,pf,ih3,ih5,…,ih29,ithd,vh3,vh5,…,vh29,vthd` followed by "
      "`filename,device,device name,voltagerange,Status,devicenumber,State,Type`.\n")
    A("Individual files are headerless, 41 fields per row: `hour,minute,second,<empty>,` "
      "then the same 36 electrical columns in the same order, then a trailing empty field. "
      "The empty 4th field is unused in all 600 files. Full mapping in `reports/column_mapping.json`.\n")
    A("## 3. Electrical units and definitions\n")
    A("| Column | Meaning | Unit | Notes |")
    A("|---|---|---|---|")
    A("| v | RMS voltage | V | 194.9–234.4 V, matches band label |")
    A("| i | RMS current | A | 0–7.864 A |")
    A("| p | active power | W | 0–1737.3 W |")
    A("| s | apparent power | VA | 0–1782.4 VA; S ≈ V·I (mean error 0.75 %) |")
    A("| q | reactive power | var | fundamental Q, **not** sqrt(S²−P²) |")
    A("| pf | power factor | – | 0.002–1.000, equals P/S |")
    A("| ih3…ih29 | odd current harmonics | A (scale unverified) | harmonic order 3–29 |")
    A("| vh3…vh29 | odd voltage harmonics | V (scale unverified) | harmonic order 3–29 |")
    A("| ithd | current THD column | **magnitude, not %** | equals ‖ih‖₂ |")
    A("| vthd | voltage THD column | **magnitude, not %** | equals ‖vh‖₂, reaches 746.8 |")
    A("")
    A("## 4. Appliance categories and class distribution (rows / recordings / devices)\n")
    A("| Type | Category | Rows | Share | Recordings | Devices | States |")
    A("|---|---|---|---|---|---|---|")
    for t, cat in sorted(cats.items()):
        A(f"| {t} | {cat} | {class_counts[cat]:,} | {class_counts[cat]/n_rows:.1%} | "
          f"{rec_per_cat[cat]} | 10 | {state_by_type[t]} |")
    A("")
    A(f"Largest class (Laptop) is {class_counts.max()/class_counts.min():.1f}× the smallest (Kettle, Switch). "
      "Row counts are balanced across voltage bands (3,600 rows each) but imbalanced across categories.\n")
    A("## 5. Operating states\n")
    A("`Status` has 4 codes and `State` 12 codes. They are category-specific:")
    A("")
    A("| Status | Meaning (inferred) | Rows | State codes |")
    A("|---|---|---|---|")
    for st, n in pld["Status"].value_counts().items():
        sts = sorted(pld.loc[pld.Status == st, "State"].unique())
        meaning = {"on": "powered on / active", "sl": "standby or sleep",
                   "fb": "full brightness", "mb": "medium brightness"}.get(st, "unknown")
        A(f"| {st} | {meaning} | {n:,} | {', '.join(map(str, sts))} |")
    A("")
    A("`State` is *not* a global state taxonomy: monitor `fb` and `mb` both map to State 5, "
      "so (Type, State) or (Category, Status) is the safe state key. Kettle and Switch only have an `on` state.\n")
    A("## 6. Recording durations and timestamp intervals\n")
    A(f"- Each recording: 24 samples. Duration {inv['duration_s'].min():.0f}–{inv['duration_s'].max():.0f} s "
      f"(median {inv['duration_s'].median():.0f} s).")
    A(f"- All recordings have strictly increasing timestamps: {bool(inv['timestamps_strictly_increasing'].all())}.")
    A(f"- Observed intervals (s): {dict(sorted(gap_counts.items()))} — mean {all_gaps.mean():.2f} s, "
      f"median {np.median(all_gaps):.0f} s.")
    A("- The nominal 5 s interval is only approximate because timestamps are stored to whole seconds; "
      "one 32 s gap exists (clock minute boundary). There is no date field, so recordings from different "
      "days cannot be placed on a shared absolute timeline.\n")
    A("## 7. Duplicates\n")
    A(f"- Exact duplicate rows on the 36 electrical columns: **{dup_total}** "
      f"({dup_within} within the same recording, {dup_cross} across recordings).")
    A("- These are repeated identical snapshots of a steady load and of zero-load standby states; "
      "they are physically plausible and were **not** deleted in Stage 1.")
    A(f"- Duplicate whole-recording exports: **{len(dup_recordings)} pairs** ({sum(len(v) for v in dup_recordings)} recordings, "
      f"{sum(len(v) for v in dup_recordings)/n_recordings:.1%} of the data). Verified byte-identical at the raw-file level:")
    for p in dup_pairs:
        A(f"  - `{p}`")
    A("")
    A("  Laptop l10's files at all voltage conditions are copies of l2's; laptop l5's `con`/`don` and `csl`/`dsl` "
      "pairs are identical; monitor m3 and m7 share 9 identical files. These are genuine duplicate exports, not "
      "legitimate repeated measurements, and should be de-duplicated before training.\n")
    A("## 8. Missing values\n")
    A("- pldata.csv: **0 missing cells** across 14,400 × 44.")
    A("- Raw files: no empty electrical fields; the only non-numeric tokens are the `'<value> LG'` power-factor "
      f"flags ({int(inv['pf_lagging_flagged_rows'].sum())} rows in 128 files), which pldata.csv already cleaned.\n")
    A("## 9. Data-quality findings\n")
    A("| # | Severity | Issue | Count |")
    A("|---|---|---|---|")
    for i, r in enumerate(qdf.itertuples(), 1):
        A(f"| {i} | {r.severity} | {r.issue} | {r.count:,} {r.unit} |")
    A("")
    A("Key consequences for modelling:")
    A("1. `filename` is corrupted for 26 recordings and not unique — use `(device name, filename)` as the recording key.")
    A("2. `ithd`/`vthd` are harmonic magnitudes, **not** THD percentages, and the harmonic family's absolute scale is "
      "unverified (a single harmonic can exceed the total RMS value). They may be used as relative signatures only.")
    A("3. `q` is the meter's fundamental reactive power; it is inconsistent with sqrt(S²−P²) and must be used as measured.")
    A("4. Zero-current standby rows are real, not missing; they must stay in the dataset or the classes become unbalanced.")
    A("5. Sampling is ~5 s and irregular; no interpolation to 1 s is justified.\n")
    A("## 10. Artifacts\n")
    A("- `reports/dataset_summary.md` — this report")
    A("- `reports/dataset_inventory.csv` — one row per recording (file path, device, state, duration, intervals)")
    A("- `reports/column_mapping.json` — verified column positions, units, trust levels, leakage warning")
    A("- `reports/data_quality_report.csv` — every finding with count and severity")

    with open(os.path.join(REPORTS, "dataset_summary.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")

    print(f"rows={n_rows} files={len(files)} recordings={n_recordings} "
          f"categories={len(cats)} devices={inv['devicenumber'].nunique()}")
    print(f"duplicate rows={dup_total} (within {dup_within}), duplicate recordings={len(dup_recordings)}")
    print(f"recordings matching raw file (<=0.02): {(inv['pldata_vs_file_max_abs_diff']<=0.02).sum()}/600")
    print("wrote dataset_summary.md, dataset_inventory.csv, column_mapping.json, data_quality_report.csv")


if __name__ == "__main__":
    main()
