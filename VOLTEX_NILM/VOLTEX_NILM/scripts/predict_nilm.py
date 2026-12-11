"""Run the selected NILM models on aggregate meter readings, and validate them.

The models take MEASURED whole-home active power (`mains_w`) on 10 s blocks and
return one estimated power per supported appliance.

Input contract
--------------
A CSV with at least:
    block_start_s, mains_w
Rows must be 10 s blocks, oldest first. Consecutive blocks may have holes; a
window is only formed when all its rows are consecutive 10 s blocks and the
holes are never filled in.

Usage
-----
    python scripts/predict_nilm.py --validate
    python scripts/predict_nilm.py --input readings.csv --out preds.csv
    python scripts/predict_nilm.py --input readings.csv --targets fridge_w

`--validate` re-runs every selected model on its held-out test split, checks that
predictions are finite and non-negative, and writes
`reports/inference_validation.md`. It does not retrain or tune anything.

Machine-learning output is advisory only. It is not electrical safety or
overload protection.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from train_cnn import (  # noqa: E402
    DATA, MODELS, build_windows, load_table, make_model, window_features,
)

SELECTION = ROOT / "config" / "nilm_selected_models.json"
REPORT = ROOT / "reports" / "inference_validation.md"


class NILMPredictor:
    """Load one saved model (neural or ridge) and predict appliance power."""

    def __init__(self, model_dir: Path, component: str | None = None) -> None:
        self.dir = Path(model_dir)
        meta = json.loads((self.dir / "metrics.json").read_text(encoding="utf-8"))
        self.target = meta["target"]
        self.window = int(meta["window_blocks"])
        self.block_s = int(meta.get("block_seconds", 10))
        ridge_path = self.dir / "ridge_baseline.json"
        self.kind = "ridge" if component == "ridge" else "neural"
        self._model = None
        if self.kind == "ridge":
            r = json.loads(ridge_path.read_text(encoding="utf-8"))
            self.coef = np.asarray(r["coef"], dtype=np.float64)
            self.intercept = float(r["intercept"])
        else:
            import torch
            ckpt = torch.load(self.dir / "model.pt", map_location="cpu", weights_only=False)
            self.arch = ckpt["arch"]
            self.window = int(ckpt["window"])
            self.block_s = int(ckpt["block_s"])
            self.x_mean = float(ckpt["x_mean"])
            self.x_std = float(ckpt["x_std"])
            self.y_mean = float(ckpt["y_mean"])
            self.y_std = float(ckpt["y_std"])
            model = make_model(self.arch, self.window, torch)
            model.load_state_dict(ckpt["state_dict"])
            model.eval()
            self._model = model

    def predict_windows(self, x: np.ndarray) -> np.ndarray:
        """x: (n_windows, window_blocks) measured mains power, oldest first."""
        if x.shape[1] != self.window:
            raise ValueError(f"{self.dir.name}: expected {self.window} blocks, got {x.shape[1]}")
        if self.kind == "ridge":
            pred = window_features(x) @ self.coef + self.intercept
        else:
            import torch
            xn = ((x - self.x_mean) / self.x_std).astype(np.float32)
            with torch.no_grad():
                pred = self._model(torch.from_numpy(xn)[:, None, :]).numpy()
            pred = pred * self.y_std + self.y_mean
        return np.clip(pred.astype(np.float64), 0.0, None)


def load_selected() -> dict:
    if not SELECTION.exists():
        raise SystemExit(f"missing {SELECTION}; run scripts/train_cnn.py first")
    return json.loads(SELECTION.read_text(encoding="utf-8"))["models"]


def predict_csv(path: Path, targets: list[str] | None, out: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    if "block_start_s" not in df or "mains_w" not in df:
        raise SystemExit("input needs `block_start_s` and `mains_w` columns")
    df = df.sort_values("block_start_s", kind="mergesort").reset_index(drop=True)
    df["segment_id"] = (df["block_start_s"].diff().fillna(10) != 10).cumsum()

    selected = load_selected()
    use = targets or list(selected)
    preds = []
    for target in use:
        if target not in selected:
            raise SystemExit(f"no selected model for {target}; available: {sorted(selected)}")
        info = selected[target]
        predictor = NILMPredictor(ROOT / info["dir"], info["component"])
        rows = []
        for _, part in df.groupby("segment_id", sort=True):
            part = part.reset_index(drop=True)
            m = part["mains_w"].to_numpy(np.float64)
            n = len(m)
            if n < predictor.window:
                continue
            starts = range(0, n - predictor.window + 1)
            xs = np.stack([m[s:s + predictor.window] for s in starts])
            vals = predictor.predict_windows(xs)
            ends = part["block_start_s"].to_numpy()[np.arange(predictor.window - 1, n)]
            rows.append(pd.DataFrame({"block_start_s": ends, target: vals}))
        if not rows:
            raise SystemExit(f"{target}: input too short for a {predictor.window}-block window")
        preds.append(pd.concat(rows, ignore_index=True).drop_duplicates("block_start_s"))
    result = preds[0]
    for p in preds[1:]:
        # inner join: emit only timestamps where every requested model has a full
        # window, so the output has no NaN estimates
        result = result.merge(p, on="block_start_s", how="inner")
    result = result.sort_values("block_start_s")
    out.parent.mkdir(parents=True, exist_ok=True)
    result.to_csv(out, index=False)
    print(f"wrote {out} ({len(result):,} predictions for {len(use)} targets)")
    return result


def validate() -> None:
    selected = load_selected()
    fanbulb_targets = {"fan_power_w", "bulb_power_w", "fan_count", "bulb_count"}
    lines = [
        "# NILM inference validation",
        "",
        "Each selected model was re-loaded from disk and run on its held-out test",
        "split (the same split used for the final test metrics). No retraining or",
        "tuning happens here.",
        "",
        "| target | component | window s | test rows | finite | non-negative | max W | status |",
        "|---|---|---:|---:|---:|---:|---:|---|",
    ]
    ok_all = True
    for target, info in sorted(selected.items()):
        predictor = NILMPredictor(ROOT / info["dir"], info["component"])
        src = ROOT / "dataset" / "processed" / ("nilm_10s_fanbulb.csv.gz" if target in fanbulb_targets else "nilm_10s.csv.gz")
        df = load_table(src)
        data = build_windows(df, target, predictor.window, int(
            json.loads((ROOT / info["dir"] / "metrics.json").read_text())["stride_blocks"]))
        te = data["split"] == "test"
        pred = predictor.predict_windows(data["x"][te])
        finite = int(np.isfinite(pred).sum())
        nonneg = int((pred >= 0).sum())
        ok = finite == len(pred) and nonneg == len(pred) and len(pred) > 0
        ok_all = ok_all and ok
        lines.append(
            f"| {target} | {info['component']} | {predictor.window * predictor.block_s} | "
            f"{len(pred):,} | {finite:,} | {nonneg:,} | {float(pred.max()):.1f} | "
            f"{'pass' if ok else 'FAIL'} |")
    lines += [
        "",
        f"Overall: **{'all selected models produce finite, non-negative predictions' if ok_all else 'FAILED'}**.",
        "",
        "## Contract used by `predict_nilm.py --input`",
        "",
        "- CSV with `block_start_s` (unix seconds, 10 s block start) and `mains_w`;",
        "- whole-home measured active power only - no appliance label, no target",
        "  power, no other unavailable-at-inference field;",
        "- a window is formed only from consecutive 10 s blocks; holes are skipped;",
        "- output rows are window-end timestamps with one power estimate per target;",
        "- estimates are clipped to >= 0 W.",
        "",
        "This output is an energy-monitoring estimate, not a safety or protection",
        "function.",
    ]
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    if not ok_all:
        raise SystemExit(1)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", type=Path, help="CSV of block_start_s,mains_w")
    ap.add_argument("--out", type=Path, default=ROOT / "reports" / "nilm_predictions.csv")
    ap.add_argument("--targets", nargs="+")
    ap.add_argument("--validate", action="store_true")
    args = ap.parse_args()
    if args.validate:
        validate()
        return
    if not args.input:
        ap.error("give --input CSV or --validate")
    predict_csv(args.input, args.targets, args.out)


if __name__ == "__main__":
    main()
