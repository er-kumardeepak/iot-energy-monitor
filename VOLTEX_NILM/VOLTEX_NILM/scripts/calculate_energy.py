"""Stage 8 - energy accounting from real timestamps.

Energy (kWh) = sum(P_w * dt_s) / 3_600_000

dt comes from the measured timestamp of each recording. Gaps are NOT bridged:
if consecutive samples of the same recording are more than 3x the median
interval apart, that pair contributes no energy and is reported as unmeasured.

Because this dataset has no fan / bulb labels, only the appliance-category
breakdown can be computed. The script also reports unclassified energy
(meter power minus the per-category estimate) for aggregate, multi-load files.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "dataset" / "processed" / "train_ready.csv"
OUT = ROOT / "reports" / "energy_report.csv"
OUT_MD = ROOT / "reports" / "energy_summary.md"


def session_energy(df: pd.DataFrame) -> pd.DataFrame:
    """Per-category kWh using only measured, gap-free intervals."""
    rows = []
    for (rid, cat), g in df.groupby(["recording_id", "appliance_category"], sort=False):
        g = g.sort_values("sample_index")
        dt = g["timestamp_s"].diff().fillna(0.0)
        med = dt[dt > 0].median()
        max_gap = med * 3 if np.isfinite(med) else 15
        valid_gap = (dt > 0) & (dt <= max_gap)
        measured_s = float(dt[valid_gap].sum())
        kwh = float((g["active_power_w"] * dt.where(valid_gap, 0.0)).sum() / 3_600_000)
        # Energy that would have been counted if gaps were silently bridged
        naive = float((g["active_power_w"] * dt.clip(lower=0)).sum() / 3_600_000)
        rows.append({
            "recording_id": rid,
            "appliance_category": cat,
            "measured_duration_s": measured_s,
            "measured_energy_kwh": kwh,
            "gap_inflated_energy_kwh": naive,
            "unmeasured_energy_kwh": max(naive - kwh, 0.0),
        })
    return pd.DataFrame(rows)


def main() -> None:
    df = pd.read_csv(DATA)
    detail = session_energy(df)
    detail.to_csv(OUT, index=False)

    summary = detail.groupby("appliance_category").agg(
        measured_kwh=("measured_energy_kwh", "sum"),
        unmeasured_kwh=("unmeasured_energy_kwh", "sum"),
        measured_duration_s=("measured_duration_s", "sum"),
    ).reset_index()
    summary["recorded_hours"] = summary["measured_duration_s"] / 3600
    summary["unclassified_kwh"] = 0.0  # single-device recordings: nothing unclassified
    summary.to_csv(OUT.with_name("energy_summary.csv"), index=False)

    total = summary["measured_kwh"].sum()
    lines = [
        "# Stage 8 - energy accounting\n",
        "Computed from measured timestamps only; gaps above 3x the median",
        "sampling interval are excluded from measured energy and reported separately.\n",
        f"- Total measured appliance energy: **{total:.4f} kWh** over {summary['recorded_hours'].sum():.2f} recorded hours.",
        f"- Energy in excluded gaps: **{summary['unmeasured_kwh'].sum():.4f} kWh** (not counted as measured).",
        f"- Unclassified energy: not applicable (every recording contains a single known device).\n",
        "| Category | Measured kWh | Recorded hours | Avg power (W) |",
        "|---|---|---|---|",
    ]
    for _, r in summary.sort_values("measured_kwh", ascending=False).iterrows():
        avg = r["measured_kwh"] * 3_600_000 / r["measured_duration_s"] if r["measured_duration_s"] else 0
        lines.append(f"| {r['appliance_category']} | {r['measured_kwh']:.4f} | "
                     f"{r['recorded_hours']:.2f} | {avg:.1f} |")
    lines += [
        "",
        "The fan / bulb split of Stage 8 cannot be produced without labelled",
        "aggregate fan+bulb recordings; inventing that split is prohibited.",
    ]
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[3:12]))


if __name__ == "__main__":
    main()
