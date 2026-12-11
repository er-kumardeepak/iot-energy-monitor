"""Stage 7 data preparation - build a 1 Hz aggregate table with appliance labels.

Input : dataset/aggregate_fan/iawe/   (meters 1..12 + labels.dat, CC BY 4.0 iAWE)
Output: dataset/aggregate_fan/iawe_1hz.csv.gz
        reports/aggregate_data_report.md

Schema of the output
--------------------
timestamp_s : integer unix second (UTC), strict 1 s grid
mains_w     : whole-home active power = meter 1 + meter 2. A single mains CT is not
              a whole-home measurement, so a second where either CT is missing is
              DROPPED, never zero-filled.
run_id      : continuous-recording id; a gap longer than `--max-gap` starts a new run
<appliance>_w : one column per sub-metered appliance. NaN where that meter has no
              observation - missing is kept visible instead of being filled with 0.

No value is simulated: every watt comes from a measured meter in the archive.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "dataset" / "aggregate_fan" / "iawe"
OUT_CSV = ROOT / "dataset" / "aggregate_fan" / "iawe_1hz.csv.gz"
REPORT = ROOT / "reports" / "aggregate_data_report.md"

MAINS_PAT = re.compile(r"mains", re.I)


def read_labels(path: Path) -> dict[int, str]:
    labels: dict[int, str] = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = re.split(r"[\s,;:]+", line, maxsplit=1)
        if len(parts) == 2 and parts[0].isdigit():
            labels[int(parts[0])] = parts[1].strip()
    return labels


def slug(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")


def load_meter(path: Path) -> pd.Series:
    """Active power (W) for one meter, on an integer-second index."""
    df = pd.read_csv(path, usecols=lambda c: c.strip() in ("timestamp", "W"))
    df.columns = [c.strip() for c in df.columns]
    if "timestamp" not in df or "W" not in df:
        raise ValueError(f"{path.name}: expected timestamp/W columns, got {list(df.columns)}")
    ts = pd.to_numeric(df["timestamp"], errors="coerce").to_numpy()
    w = pd.to_numeric(df["W"], errors="coerce").to_numpy()
    ok = np.isfinite(ts) & np.isfinite(w)
    ser = pd.Series(w[ok], index=np.floor(ts[ok]).astype("int64"))
    ser = ser.groupby(level=0).mean().sort_index()
    return ser[~ser.index.duplicated(keep="last")]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--src", type=Path, default=SRC)
    ap.add_argument("--max-gap", type=int, default=60,
                    help="seconds; a longer hole splits the recording into a new run")
    ap.add_argument("--min-run-hours", type=float, default=0.5)
    args = ap.parse_args()

    labels_path = args.src / "labels.dat"
    if not labels_path.exists():
        raise SystemExit(f"missing {labels_path}; run scripts/fetch_aggregate_data.py first")
    labels = read_labels(labels_path)
    print("meters:", labels)

    mains_meters = [m for m, lab in labels.items() if MAINS_PAT.search(lab)]
    if len(mains_meters) != 2:
        raise SystemExit(f"expected exactly two mains meters, found {mains_meters}")

    stats, series = [], {}
    for meter, label in sorted(labels.items()):
        path = args.src / f"{meter}.csv"
        if not path.exists():
            print(f"  missing {path.name}, skipping meter {meter} ({label})")
            continue
        s = load_meter(path)
        series[meter] = s
        stats.append({
            "meter": meter, "label": label, "samples": len(s),
            "start": pd.to_datetime(int(s.index[0]), unit="s", utc=True),
            "end": pd.to_datetime(int(s.index[-1]), unit="s", utc=True),
            "mean_w": float(s.mean()), "max_w": float(s.max()),
        })
        print(f"  {meter:>2}  {label:22s} {len(s):>9,} samples  "
              f"mean {s.mean():8.1f} W  max {s.max():8.1f} W")

    m1, m2 = (series[m] for m in mains_meters)
    idx = m1.index.intersection(m2.index).sort_values()
    mains_w = pd.Series((m1.reindex(idx).to_numpy() + m2.reindex(idx).to_numpy()), index=idx)

    gap = np.diff(idx.to_numpy())
    run_id = np.concatenate([[0], np.cumsum(gap > args.max_gap)])

    table = pd.DataFrame({"mains_w": mains_w.to_numpy(), "run_id": run_id}, index=idx)
    seen: dict[str, int] = {}
    for meter, label in sorted(labels.items()):
        if meter in mains_meters or meter not in series:
            continue
        base = slug(label)
        seen[base] = seen.get(base, 0) + 1
        # two meters can share an appliance name (iAWE has two air conditioners);
        # keep them separate rather than silently overwriting or summing them
        col = f"{base}_w" if seen[base] == 1 else f"{base}_m{meter}_w"
        table[col] = series[meter].reindex(idx).to_numpy()

    sizes = table.groupby("run_id").size()
    keep = sizes[sizes >= args.min_run_hours * 3600].index
    dropped = len(sizes) - len(keep)
    table = table[table["run_id"].isin(keep)].copy()
    table.index.name = "timestamp_s"
    table.reset_index().to_csv(OUT_CSV, index=False, compression="gzip")

    app_columns = [c for c in table.columns if c.endswith("_w") and c != "mains_w"]
    span = int(table.index.max() - table.index.min() + 1)
    lines = [
        "# Stage 7 aggregate data report\n",
        "Source: **iAWE** - Indian Dataset for Ambient Water and Energy, official archive",
        "(Zenodo record 24361973, `electricity.tar.gz`, CC BY 4.0). One home in New Delhi,",
        "1 Hz, 12 meters. Downloaded and checksum-verified by `scripts/fetch_aggregate_data.py`.\n",
        "## Meter inventory (measured, from `labels.dat`)\n",
        "| meter | label | samples | mean W | max W | first timestamp | last timestamp |",
        "|---:|---|---:|---:|---:|---|---|",
        *[f"| {r['meter']} | {r['label']} | {r['samples']:,} | {r['mean_w']:.1f} | "
          f"{r['max_w']:.1f} | {r['start']:%Y-%m-%d %H:%M} | {r['end']:%Y-%m-%d %H:%M} |"
          for r in stats],
        "",
        "## Aligned table",
        f"- output: `{OUT_CSV.relative_to(ROOT)}`",
        f"- rows: {len(table):,} observed 1 s samples (the source drops seconds:",
        f"  {100.0 * (np.diff(np.sort(table.index.to_numpy())) > 1).mean():.1f} % of gaps are > 1 s; this is",
        "  NOT a continuous 1 s recording and windows must not ignore those holes)",
        f"- span: {pd.to_datetime(int(table.index.min()), unit='s', utc=True)} -> "
        f"{pd.to_datetime(int(table.index.max()), unit='s', utc=True)}",
        f"- continuous runs kept: {len(keep)} (dropped {dropped} shorter than "
        f"{args.min_run_hours} h)",
        f"- coverage of the wall-clock span: {100.0 * len(table) / max(span, 1):.1f} %",
        f"- whole-home power: meter {' + meter '.join(str(m) for m in mains_meters)}",
        "",
        "## Sub-metered channels",
        "| column | observations | mean W | on-fraction (>=10 W) | max W |",
        "|---|---:|---:|---:|---:|",
    ]
    for c in app_columns:
        v = table[c]
        n = int(v.notna().sum())
        if n == 0:
            lines.append(f"| {c} | 0 | - | - | - |")
            continue
        lines.append(f"| {c} | {n:,} ({100.0 * n / len(table):.1f} %) | {v.mean():.1f} | "
                     f"{100.0 * (v.fillna(0) >= 10).mean():.1f} % | {v.max():.1f} |")
    lines += [
        "",
        "## Findings that constrain Stage 7",
        "- **No fan channel and no lighting channel exist in this archive.** `labels.dat` meters",
        "  `mains`, `fridge`, `air conditioner` (x2), `washing machine`, `laptop computer`, `iron`,",
        "  `kitchen outlets`, `television`, `water filter`, `water motor`.",
        "- So the CNN is trained and validated here on the real aggregate signals this source",
        "  does provide. The fan + bulb objective still requires recordings of the VOLTIX",
        "  fan/bulb installation - see `scripts/collect_load_data.py`.",
        "- Appliance columns are NaN outside their metered coverage; they are never zero-filled,",
        "  because a missing meter is not a switched-off appliance.",
        "- `water_motor_w` contains 32767 W sentinel values; the modelling table",
        "  (`scripts/prepare_nilm_dataset.py`) turns values > 10000 W into NaN.",
        "- fan_count (0-7) and bulb_count (0-5) stay untrainable: no public or project source",
        "  records per-fixture counts. They are reported missing, not invented.",
    ]
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nwrote {OUT_CSV} ({len(table):,} rows, {len(app_columns)} appliance channels)")
    print(f"wrote {REPORT}")


if __name__ == "__main__":
    main()
