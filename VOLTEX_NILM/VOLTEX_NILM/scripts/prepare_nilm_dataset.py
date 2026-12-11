"""Prepare a reproducible aggregate NILM table from the measured iAWE archive.

Input : dataset/aggregate_fan/iawe_1hz.csv.gz
        (built by scripts/build_aggregate_dataset.py from the official iAWE
        archive, Zenodo record 24361973, CC BY 4.0)
Output: dataset/processed/nilm_10s.csv.gz
        reports/nilm_data_quality.md
        config/nilm_schema.json

Why 10 s blocks
---------------
The iAWE archive is nominally 1 Hz but the mains meters drop individual seconds:
about 23 % of consecutive samples are 2-5 s apart. A strict 1 s contiguous
window would leave only ~84 fridge windows, which is not enough to train or
evaluate a model. We therefore resample onto non-overlapping 10 s blocks and
keep a block only when at least 60 % of its 10 seconds were actually measured
for that channel. A kept block value is the mean of the observed seconds - a
measured average, never an interpolation or a zero-fill. Blocks that fail the
threshold stay missing (NaN); they are not replaced.

Windows never cross a `segment_id` (a run of consecutive 10 s blocks), so no
window spans a gap or a separate recording session. Raw files are never
modified. Every repair is counted and reported.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "dataset" / "aggregate_fan" / "iawe_1hz.csv.gz"
OUT = ROOT / "dataset" / "processed" / "nilm_10s.csv.gz"
REPORT = ROOT / "reports" / "nilm_data_quality.md"
SCHEMA = ROOT / "config" / "nilm_schema.json"

# iAWE meter 12 (water motor) emits 32767 / 32513 W sentinels; no domestic motor
# in this home draws >10 kW, so anything above this is treated as a sensor fault.
DEFAULT_MAX_APPLIANCE_W = 10_000.0
BLOCK_S = 10
MIN_SECONDS_PER_BLOCK = 6          # >=60 % of a block must be measured
WINDOW_BLOCKS = 18
STRIDE_BLOCKS = 6


def contiguous_segments(block_start: np.ndarray, block_s: int) -> np.ndarray:
    """Assign an increasing id to each run of consecutive blocks."""
    breaks = np.flatnonzero(np.diff(block_start) != block_s) + 1
    seg = np.zeros(len(block_start), dtype=np.int64)
    seg[breaks] = 1
    return np.cumsum(seg)


def count_windows(block_start: np.ndarray, window: int, stride: int) -> int:
    if len(block_start) == 0:
        return 0
    breaks = np.flatnonzero(np.diff(block_start) != BLOCK_S) + 1
    n = 0
    for idx in np.split(np.arange(len(block_start)), breaks):
        if len(idx) >= window:
            n += (len(idx) - window) // stride + 1
    return n


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--src", type=Path, default=SRC)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--max-appliance-w", type=float, default=DEFAULT_MAX_APPLIANCE_W)
    ap.add_argument("--on-threshold-w", type=float, default=10.0)
    args = ap.parse_args()

    if not args.src.exists():
        raise SystemExit(f"missing {args.src}; run scripts/build_aggregate_dataset.py first")

    print(f"reading {args.src} ...")
    df = pd.read_csv(args.src)
    n_raw = len(df)

    required = {"timestamp_s", "mains_w", "run_id"}
    missing_cols = required - set(df.columns)
    if missing_cols:
        raise SystemExit(f"{args.src.name} is missing columns: {sorted(missing_cols)}")

    df = df.sort_values("timestamp_s", kind="mergesort").reset_index(drop=True)
    dup_ts = int(df["timestamp_s"].duplicated().sum())
    if dup_ts:
        df = df.drop_duplicates("timestamp_s", keep="last").reset_index(drop=True)

    targets = [c for c in df.columns if c.endswith("_w") and c != "mains_w"]
    channels = ["mains_w", *targets]

    # ------------------------------------------------------------- 1 s validation
    ts = df["timestamp_s"].to_numpy(np.int64)
    dt = np.diff(ts)
    spacing = pd.Series(dt).value_counts().head(5).to_dict()
    n_short_gaps = int((dt > 1).sum())
    pct_short_gaps = 100.0 * n_short_gaps / max(len(dt), 1)

    # ----------------------------------------------------------- impossible values
    repairs: dict[str, dict[str, int]] = {}
    for c in channels:
        bad_inf = int(np.isinf(df[c].to_numpy(float)).sum())
        if bad_inf:
            df.loc[np.isinf(df[c]), c] = np.nan
            repairs.setdefault(c, {})["infinite_to_nan"] = bad_inf

    if (df["mains_w"] < 0).any():
        n = int((df["mains_w"] < 0).sum())
        df.loc[df["mains_w"] < 0, "mains_w"] = np.nan
        repairs.setdefault("mains_w", {})["negative_to_nan"] = n

    for c in targets:
        neg = int((df[c] < 0).sum())
        big = int((df[c] > args.max_appliance_w).sum())
        if neg:
            df.loc[df[c] < 0, c] = 0.0
            repairs.setdefault(c, {})["negative_clamped_to_zero"] = neg
        if big:
            df.loc[df[c] > args.max_appliance_w, c] = np.nan
            repairs.setdefault(c, {})["above_max_appliance_w_to_nan"] = big

    # --------------------------------------------------------------- 10 s blocks
    df["block_start_s"] = (df["timestamp_s"] // BLOCK_S) * BLOCK_S
    grouped = df.groupby("block_start_s", sort=True)

    block = grouped.size().rename("seconds").to_frame()
    block["mains_w"] = grouped["mains_w"].mean()
    block.loc[block["seconds"] < MIN_SECONDS_PER_BLOCK, "mains_w"] = np.nan

    observed = {}
    for c in targets:
        cnt = grouped[c].count()
        mean = grouped[c].mean()
        observed[c] = cnt
        block[c] = mean.where(cnt >= MIN_SECONDS_PER_BLOCK)

    block = block.dropna(subset=["mains_w"]).copy()
    block.index.name = "block_start_s"
    block["segment_id"] = contiguous_segments(block.index.to_numpy(np.int64), BLOCK_S)
    block = block.reset_index()
    block = block[["block_start_s", "mains_w", "segment_id", *targets]]

    seg_sizes = block.groupby("segment_id").size()
    n_seg = int(len(seg_sizes))

    # ---------------------------------------------------------------- schema
    schema = {
        "dataset": str(OUT.relative_to(ROOT)).replace("\\", "/"),
        "source": {
            "name": "iAWE - Indian Dataset for Ambient Water and Energy",
            "custodian": "Zenodo record 24361973",
            "license": "CC BY 4.0",
            "url": "https://zenodo.org/records/24361973/files/electricity.tar.gz",
            "sha256": "70fb99369a658d4817427de24dfc1be81889e49dd743f2aa08349793f45145f6",
            "native_seconds": 1,
            "homes": 1,
        },
        "resampling": {
            "block_seconds": BLOCK_S,
            "min_observed_seconds_per_block": MIN_SECONDS_PER_BLOCK,
            "value": "mean of the observed 1 s samples inside the block",
            "missing_policy": "NaN kept; no interpolation and no zero-fill",
        },
        "timestamp_column": "block_start_s",
        "session_column": "segment_id",
        "aggregate_inputs": ["mains_w"],
        "aggregate_definition": "meter 1 + meter 2 whole-home active power (W)",
        "targets": targets,
        "on_threshold_w": args.on_threshold_w,
        "window": {"length_blocks": WINDOW_BLOCKS, "stride_blocks": STRIDE_BLOCKS,
                   "length_seconds": WINDOW_BLOCKS * BLOCK_S},
        "rows": int(len(block)),
        "columns": list(block.columns),
    }
    SCHEMA.parent.mkdir(parents=True, exist_ok=True)
    SCHEMA.write_text(json.dumps(schema, indent=2), encoding="utf-8")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    block.to_csv(OUT, index=False, compression="gzip")
    print(f"wrote {OUT} ({len(block):,} rows, {n_seg:,} sessions)")

    # ---------------------------------------------------------------- checks
    app = block[targets]
    sub_sum = app.sum(axis=1, min_count=1)
    both = sub_sum.notna() & block["mains_w"].notna()
    over = both & (sub_sum > block["mains_w"] * 1.10 + 50.0)
    over_pct = 100.0 * over.sum() / max(int(both.sum()), 1)

    # ---------------------------------------------------------------- report
    lines = [
        "# NILM data-quality and schema report",
        "",
        "Generated by `scripts/prepare_nilm_dataset.py` from the measured iAWE archive.",
        "Raw files are never modified; every repair is listed below.",
        "",
        "## Provenance",
        "",
        "| item | value |",
        "|---|---|",
        "| dataset | iAWE - Indian Dataset for Ambient Water and Energy |",
        "| custodian | Zenodo record 24361973 |",
        "| license | CC BY 4.0 |",
        "| source file | `electricity.tar.gz` |",
        "| SHA-256 | `70fb99369a658d4817427de24dfc1be81889e49dd743f2aa08349793f45145f6` |",
        "| native sampling | 1 Hz, integer unix seconds (UTC) |",
        "| households | 1 (New Delhi) |",
        "| citation | Nipun Batra et al., *iAWE: Indian Dataset for Ambient Water and Energy* (2013) |",
        "| raw table | `dataset/aggregate_fan/iawe_1hz.csv.gz` |",
        f"| modelling table | `{OUT.relative_to(ROOT)}` |",
        "",
        "## Structure checks",
        "",
        f"- 1 s rows read: {n_raw:,}",
        f"- duplicate timestamps removed: {dup_ts:,}",
        f"- most common 1 s spacings (s): {spacing}",
        f"- consecutive 1 s samples separated by a hole: {n_short_gaps:,} "
        f"({pct_short_gaps:.1f} %)",
        f"- run_id values in the 1 Hz table: {int(df['run_id'].nunique())}",
        "",
        "## Resampling rule (explicit)",
        "",
        f"- non-overlapping **{BLOCK_S} s blocks**; a block is kept only if at least "
        f"**{MIN_SECONDS_PER_BLOCK} of {BLOCK_S}** one-second samples were measured;",
        "- the block value is the **mean of the measured seconds** (a measured average,",
        "  not an interpolation), so no synthetic load value enters the table;",
        "- blocks below the threshold stay NaN and are never zero-filled;",
        "- `segment_id` is a run of consecutive 10 s blocks; windows never cross one.",
        "",
        "## Aggregate channel",
        "",
        f"- blocks: {len(block):,}",
        f"- sessions (contiguous block runs): {n_seg:,}",
        f"- session length: shortest {int(seg_sizes.min()):,} blocks, median "
        f"{int(seg_sizes.median()):,}, longest {int(seg_sizes.max()):,}",
        "",
        "| column | observations | coverage | mean W | p99 W | max W |",
        "|---|---:|---:|---:|---:|---:|",
        f"| mains_w | {block['mains_w'].notna().sum():,} | "
        f"{100 * block['mains_w'].notna().mean():.1f} % | {block['mains_w'].mean():.1f} | "
        f"{block['mains_w'].quantile(0.99):.1f} | {block['mains_w'].max():.1f} |",
        "",
        "## Appliance targets",
        "",
        "Coverage is the share of 10 s blocks in which that meter met the measurement",
        "threshold. Missing stays NaN: a stopped meter is **not** an appliance in the",
        "OFF state.",
        "",
        "| target | blocks | coverage | sessions | mean W | median W | "
        f"ON fraction (>={args.on_threshold_w:g} W) | max W | "
        f"windows (window={WINDOW_BLOCKS}, stride={STRIDE_BLOCKS}) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]

    target_windows = {}
    for c in targets:
        s = block[c]
        n = int(s.notna().sum())
        if n == 0:
            lines.append(f"| {c} | 0 | 0.0 % | 0 | - | - | - | - | 0 |")
            target_windows[c] = 0
            continue
        n_seg_t = int(block.loc[s.notna(), "segment_id"].nunique())
        valid = block.loc[s.notna(), ["block_start_s", c]]
        nw = count_windows(valid["block_start_s"].to_numpy(np.int64),
                           WINDOW_BLOCKS, STRIDE_BLOCKS)
        target_windows[c] = nw
        lines.append(
            f"| {c} | {n:,} | {100 * s.notna().mean():.1f} % | {n_seg_t} | "
            f"{s.mean():.1f} | {s.median():.1f} | "
            f"{100 * (s.dropna() >= args.on_threshold_w).mean():.1f} % | {s.max():.1f} | {nw:,} |"
        )

    lines += [
        "",
        "## Repairs and rejected values",
        "",
        "| channel | repair | count |",
        "|---|---|---:|",
    ]
    if repairs:
        for c, kinds in repairs.items():
            for kind, n in kinds.items():
                lines.append(f"| {c} | {kind} | {n:,} |")
    else:
        lines.append("| - | none | 0 |")

    lines += [
        "",
        "## Aggregate / sub-meter consistency",
        "",
        f"- blocks with both mains and at least one sub-meter: {int(both.sum()):,}",
        f"- blocks where the sub-meter sum exceeds mains by >10 % + 50 W: "
        f"{int(over.sum()):,} ({over_pct:.3f} %)",
        "- those blocks are flagged here but not deleted: un-metered loads and CT",
        "  placement mean the sub-meter sum is a lower bound, not an equality.",
        "",
        "## Target availability verdict",
        "",
    ]
    min_windows = 500
    for c in targets:
        s = block[c]
        on_blocks = int((s >= args.on_threshold_w).sum())
        nw = target_windows[c]
        if nw < min_windows:
            lines.append(f"- `{c}`: **insufficient for NILM** - only {nw:,} usable "
                         f"windows ({on_blocks:,} ON blocks). Not trained.")
        elif on_blocks < 200:
            lines.append(f"- `{c}`: only {on_blocks:,} ON blocks; trainable support is "
                         "too thin for a trustworthy ON/OFF evaluation.")
        else:
            lines.append(f"- `{c}`: trainable - {nw:,} windows, {on_blocks:,} ON blocks.")

    lines += [
        "",
        "## Not present in this source (cannot be trained)",
        "",
        "- `fan_w` / fan count: iAWE meters no fan channel.",
        "- `bulb_w` / light power / bulb count: iAWE meters no lighting channel.",
        "- `heater_w`: no heater sub-meter; `kitchen_outlets_w` is an outlet circuit,",
        "  not a labelled heater.",
        "",
        "Training these requires synchronized, timestamped aggregate + appliance",
        "measurements from the actual installation (1 Hz or faster), with a metered",
        "channel for each target and its ON/OFF ground truth.",
    ]
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {REPORT}")
    print(f"wrote {SCHEMA}")


if __name__ == "__main__":
    main()
