"""Train and evaluate sequence-to-point NILM models on measured aggregate data.

Data: `dataset/processed/nilm_10s.csv.gz` (built by
`scripts/prepare_nilm_dataset.py` from iAWE, CC BY 4.0).

Input  : `mains_w` window (whole-home active power, measured)
Target : the metered power of ONE appliance at the last block of the window.

Leakage controls
----------------
* Windows are cut only inside one `segment_id` (a run of consecutive 10 s
  blocks), so no window crosses a gap or a recording session.
* Whole segments, ordered chronologically, are assigned to train / validation /
  test. A segment is never split across splits, so no sample, and no overlapping
  window, is shared between splits.
* Normalisation statistics, baselines and early stopping use train/validation
  data only. The test split is evaluated once, after model selection.
* One home only: this cannot demonstrate cross-home generalisation.

Usage
-----
    python scripts/train_cnn.py --targets fridge_w
    python scripts/train_cnn.py --targets air_conditioner_w --arch gru
    python scripts/train_cnn.py --targets fridge_w air_conditioner_w television_w

Writes `models/nilm/<target>_<arch>_w<blocks>/{model.pt, metrics.json, metadata.json,
training_curve.png, predictions.png, README.md}` and refreshes
`reports/nilm_model_report.md` + `reports/nilm_model_comparison.csv`.
"""

from __future__ import annotations

import argparse
import json
import platform
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "dataset" / "processed" / "nilm_10s.csv.gz"
MODELS = ROOT / "models" / "nilm"
REPORT = ROOT / "reports" / "nilm_model_report.md"
COMPARISON = ROOT / "reports" / "nilm_model_comparison.csv"
BLOCK_S = 10
ON_THRESHOLD_W = 10.0

SPLIT_FRACS = (0.70, 0.15, 0.15)


# ------------------------------------------------------------------ data/splits
def load_table(path: Path = DATA) -> pd.DataFrame:
    if not path.exists():
        raise SystemExit(f"missing {path}; run scripts/prepare_nilm_dataset.py first")
    df = pd.read_csv(path)
    return df.sort_values("block_start_s", kind="mergesort").reset_index(drop=True)


def build_windows(df: pd.DataFrame, target: str, window: int, stride: int) -> dict:
    """Sliding windows inside a segment; segments are split chronologically."""
    valid = df[["block_start_s", "segment_id", "mains_w", target]].dropna()
    if valid.empty:
        raise SystemExit(f"target {target} has no usable rows")

    seg_windows: list[tuple[int, int, np.ndarray, np.ndarray, np.ndarray]] = []
    for seg, part in valid.groupby("segment_id", sort=True):
        part = part.reset_index(drop=True)
        n = len(part)
        if n < window:
            continue
        x = part["mains_w"].to_numpy(np.float32)
        y = part[target].to_numpy(np.float32)
        ts = part["block_start_s"].to_numpy(np.int64)
        starts = np.arange(0, n - window + 1, stride)
        if len(starts) == 0:
            continue
        ends = starts + window - 1
        xs = np.stack([x[s:s + window] for s in starts])
        seg_windows.append((int(seg), len(starts), xs, y[ends], ts[ends]))

    if not seg_windows:
        raise SystemExit(f"target {target}: no window fits in any segment")

    # Assign WHOLE segments to splits (chronological) so no segment, and no
    # overlapping window, is shared between train/val/test.
    counts = np.array([item[1] for item in seg_windows], dtype=int)
    cum = np.cumsum(counts)
    total = int(cum[-1]) if len(cum) else 0
    tr_limit = total * SPLIT_FRACS[0]
    va_limit = total * (SPLIT_FRACS[0] + SPLIT_FRACS[1])
    seg_phase = []
    for c in cum:
        if c <= tr_limit:
            seg_phase.append("train")
        elif c <= va_limit:
            seg_phase.append("val")
        else:
            seg_phase.append("test")
    # guarantee at least one segment per split
    if len(set(seg_phase)) < 3:
        seg_phase = ["train"] * (len(seg_windows) - 2) + ["val", "test"]

    X, Y, T, S, split = [], [], [], [], []
    for phase, (seg, count, xs, ys, ts) in zip(seg_phase, seg_windows):
        for i in range(count):
            X.append(xs[i])
            Y.append(ys[i])
            T.append(ts[i])
            S.append(seg)
            split.append(phase)
    return {
        "x": np.stack(X),
        "y": np.asarray(Y, np.float32),
        "t_end": np.asarray(T, np.int64),
        "segment_id": np.asarray(S, np.int64),
        "split": np.asarray(split),
    }


# ----------------------------------------------------------------------- models
def make_model(arch: str, window: int, torch):
    import torch.nn as nn

    class Seq2PointCNN(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.features = nn.Sequential(
                nn.Conv1d(1, 32, kernel_size=5, padding=2), nn.BatchNorm1d(32), nn.ReLU(),
                nn.Conv1d(32, 64, kernel_size=5, padding=2), nn.BatchNorm1d(64), nn.ReLU(),
                nn.MaxPool1d(2),
                nn.Conv1d(64, 64, kernel_size=3, padding=1), nn.BatchNorm1d(64), nn.ReLU(),
            )
            self.head = nn.Sequential(
                nn.AdaptiveAvgPool1d(1), nn.Flatten(),
                nn.Linear(64, 64), nn.ReLU(), nn.Dropout(0.1),
                nn.Linear(64, 1),
            )

        def forward(self, x):  # (B, 1, W) -> (B,)
            return self.head(self.features(x)).squeeze(-1)

    class Seq2SeqGRU(nn.Module):
        """Small encoder-decoder: CNN encoder + GRU, predicts the last step."""

        def __init__(self) -> None:
            super().__init__()
            self.encoder = nn.Sequential(
                nn.Conv1d(1, 32, kernel_size=5, padding=2), nn.ReLU(),
                nn.Conv1d(32, 48, kernel_size=5, padding=2), nn.ReLU(),
            )
            self.gru = nn.GRU(48, 64, num_layers=1, batch_first=True)
            self.head = nn.Sequential(nn.Dropout(0.1), nn.Linear(64, 1))

        def forward(self, x):  # (B, 1, W)
            h = self.encoder(x).transpose(1, 2)      # (B, W, 48)
            out, _ = self.gru(h)                     # (B, W, 64)
            return self.head(out[:, -1, :]).squeeze(-1)

    if arch == "gru":
        return Seq2SeqGRU()
    return Seq2PointCNN()


RIDGE_FEATURES = [
    "mean", "std", "min", "max", "median", "p25", "p75",
    "abs_diff_sum", "second_half_mean", "first_half_mean", "last_sample",
]


def window_features(x: np.ndarray) -> np.ndarray:
    return np.column_stack([
        x.mean(1), x.std(1), x.min(1), x.max(1), np.median(x, 1),
        np.percentile(x, 25, axis=1), np.percentile(x, 75, axis=1),
        np.abs(np.diff(x, axis=1)).sum(1),
        x[:, x.shape[1] // 2:].mean(1), x[:, : x.shape[1] // 2].mean(1),
        x[:, -1],
    ])


def ridge_baseline(x_tr, y_tr, x_te):
    """Classical regularised regression on window statistics (no deep learning)."""
    from sklearn.linear_model import Ridge

    model = Ridge(alpha=1.0).fit(window_features(x_tr), y_tr)
    return model.predict(window_features(x_te)), model


# --------------------------------------------------------------------- metrics
def power_metrics(y_true, y_pred) -> dict:
    from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

    a, p = y_true >= ON_THRESHOLD_W, y_pred >= ON_THRESHOLD_W
    tp = int((a & p).sum())
    fp = int((~a & p).sum())
    fn = int((a & ~p).sum())
    tn = int((~a & ~p).sum())
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    out = {
        "mae_w": float(mean_absolute_error(y_true, y_pred)),
        "rmse_w": float(np.sqrt(mean_squared_error(y_true, y_pred))),
        "r2": float(r2_score(y_true, y_pred)) if len(y_true) > 1 else float("nan"),
        "on_off_precision": float(precision),
        "on_off_recall": float(recall),
        "on_off_f1": float(f1),
        "on_off_accuracy": float((tp + tn) / max(len(y_true), 1)),
        "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "n": int(len(y_true)),
        "true_on_fraction": float(a.mean()),
    }
    return out


def energy_metrics(y_true, y_pred, n_windows, stride_blocks) -> dict:
    # each evaluated window end stands for `stride_blocks` blocks of BLOCK_S seconds
    seconds = n_windows * stride_blocks * BLOCK_S
    # W * s / 3_600_000 = kWh
    kwh_actual = float(y_true.sum() * BLOCK_S * stride_blocks / 3_600_000.0)
    kwh_pred = float(y_pred.sum() * BLOCK_S * stride_blocks / 3_600_000.0)
    err = 100.0 * (kwh_pred - kwh_actual) / kwh_actual if kwh_actual > 0 else float("nan")
    return {
        "energy_kwh_actual": kwh_actual,
        "energy_kwh_pred": kwh_pred,
        "energy_error_pct": float(err),
        "evaluated_hours": float(seconds / 3600.0),
    }


# ---------------------------------------------------------------------- training
def train_one(df: pd.DataFrame, target: str, args, torch, nn) -> dict:
    data = build_windows(df, target, args.window, args.stride)
    x, y, split = data["x"], data["y"], data["split"]
    tr, va, te = (split == "train"), (split == "val"), (split == "test")
    print(f"  windows: train {tr.sum():,}  val {va.sum():,}  test {te.sum():,}")
    if tr.sum() < 100 or va.sum() < 20 or te.sum() < 20:
        raise SystemExit(f"{target}: not enough windows "
                         f"({tr.sum()}/{va.sum()}/{te.sum()}); need 100/20/20")

    torch.manual_seed(args.seed)
    np.random.seed(args.seed)

    # chronological subsample of train windows, evenly spaced (never random)
    tr_idx = np.flatnonzero(tr)
    if len(tr_idx) > args.max_train_windows:
        tr_idx = tr_idx[np.linspace(0, len(tr_idx) - 1, args.max_train_windows).astype(int)]

    x_mean = float(x[tr_idx].mean())
    x_std = float(x[tr_idx].std()) or 1.0
    y_mean = float(y[tr_idx].mean())
    y_std = float(y[tr_idx].std()) or 1.0

    Xn = ((x - x_mean) / x_std).astype(np.float32)
    Yn = ((y - y_mean) / y_std).astype(np.float32)

    Xtr = torch.from_numpy(Xn[tr_idx])[:, None, :]
    Ytr = torch.from_numpy(Yn[tr_idx])
    Xva = torch.from_numpy(Xn[va])[:, None, :]
    Yva = torch.from_numpy(Yn[va])

    model = make_model(args.arch, args.window, torch)
    opt = torch.optim.Adam(model.parameters(), lr=args.lr)
    sched = torch.optim.lr_scheduler.ReduceLROnPlateau(opt, factor=0.5, patience=2,
                                                       min_lr=1e-5)
    loss_fn = nn.MSELoss()

    best_val, best_state, bad, hist = float("inf"), None, 0, []
    n = len(Xtr)
    for epoch in range(1, args.epochs + 1):
        model.train()
        perm = torch.randperm(n)
        total = 0.0
        for i in range(0, n, args.batch_size):
            b = perm[i:i + args.batch_size]
            opt.zero_grad()
            loss = loss_fn(model(Xtr[b]), Ytr[b])
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 5.0)
            opt.step()
            total += float(loss.detach()) * len(b)
        model.eval()
        with torch.no_grad():
            val = float(loss_fn(model(Xva), Yva))
        sched.step(val)
        hist.append({"epoch": epoch, "train_mse": total / n, "val_mse": val,
                     "lr": float(opt.param_groups[0]["lr"])})
        print(f"    epoch {epoch:2d}  train MSE {total / n:.4f}  val MSE {val:.4f}")
        if val < best_val - 1e-6:
            best_val, bad = val, 0
            best_state = {k: v.clone() for k, v in model.state_dict().items()}
        else:
            bad += 1
            if bad >= args.patience:
                print(f"    early stop at epoch {epoch}")
                break

    if best_state is not None:
        model.load_state_dict(best_state)
    model.eval()

    with torch.no_grad():
        pred = model(torch.from_numpy(Xn[te])[:, None, :]).numpy() * y_std + y_mean
        pred_va = model(torch.from_numpy(Xn[va])[:, None, :]).numpy() * y_std + y_mean
    pred = np.clip(pred, 0, None)
    pred_va = np.clip(pred_va, 0, None)
    y_te = y[te]

    # baselines trained on the same train windows / evaluated on the same test ends
    const = np.full_like(y_te, y_mean)
    ridge, ridge_model = ridge_baseline(x[tr_idx], y[tr_idx], x[te])
    ridge = np.clip(ridge, 0, None)
    ridge_va = np.clip(ridge_baseline(x[tr_idx], y[tr_idx], x[va])[0], 0, None)
    const_va = np.full_like(y[va], y_mean)

    validation = {
        "cnn": power_metrics(y[va], pred_va),
        "baseline_constant": power_metrics(y[va], const_va),
        "baseline_ridge": power_metrics(y[va], ridge_va),
    }
    metrics = {
        "cnn": {**power_metrics(y_te, pred),
                **energy_metrics(y_te, pred, int(te.sum()), args.stride)},
        "baseline_constant": {**power_metrics(y_te, const),
                              **energy_metrics(y_te, const, int(te.sum()), args.stride)},
        "baseline_ridge": {**power_metrics(y_te, ridge),
                           **energy_metrics(y_te, ridge, int(te.sum()), args.stride)},
    }

    n_params = int(sum(p.numel() for p in model.parameters()))
    out_dir = MODELS / f"{target}_{args.arch}_w{args.window}"
    out_dir.mkdir(parents=True, exist_ok=True)
    torch.save({
        "state_dict": model.state_dict(),
        "arch": args.arch,
        "window": args.window,
        "stride": args.stride,
        "block_s": BLOCK_S,
        "target": target,
        "x_mean": x_mean, "x_std": x_std,
        "y_mean": y_mean, "y_std": y_std,
            }, out_dir / "model.pt")
    (out_dir / "ridge_baseline.json").write_text(json.dumps({
        "model": "ridge_on_window_statistics",
        "alpha": 1.0,
        "features": RIDGE_FEATURES,
        "feature_order": "see scripts/train_cnn.py::window_features",
        "coef": ridge_model.coef_.tolist(),
        "intercept": float(ridge_model.intercept_),
        "target": target,
        "window_blocks": args.window,
        "block_seconds": BLOCK_S,
        "on_threshold_w": ON_THRESHOLD_W,
        "note": "predictions are clipped to >= 0 at inference",
    }, indent=2), encoding="utf-8")

    record = {
        "target": target,
        "arch": args.arch,
        "data": str(DATA.relative_to(ROOT)).replace("\\", "/"),
        "window_blocks": args.window,
        "window_seconds": args.window * BLOCK_S,
        "stride_blocks": args.stride,
        "block_seconds": BLOCK_S,
        "split": {
            "policy": "whole 10 s-block segments assigned chronologically; "
                      "windows only inside a segment; test untouched during tuning",
            "fractions": {"train": SPLIT_FRACS[0], "val": SPLIT_FRACS[1],
                          "test": SPLIT_FRACS[2]},
            "train_segments": int(np.unique(data["segment_id"][tr]).size),
            "val_segments": int(np.unique(data["segment_id"][va]).size),
            "test_segments": int(np.unique(data["segment_id"][te]).size),
        },
        "windows": {"train": int(tr.sum()), "train_used": int(len(tr_idx)),
                    "val": int(va.sum()), "test": int(te.sum())},
        "normalisation": {"mains_mean_w": x_mean, "mains_std_w": x_std,
                          "target_mean_w": y_mean, "target_std_w": y_std},
        "on_threshold_w": ON_THRESHOLD_W,
        "best_val_mse_normalised": best_val,
        "epochs_run": len(hist),
        "parameters": n_params,
        "seed": args.seed,
        "train_seconds": 0.0,
        "history": hist,
        "validation": validation,
        "test": metrics,
    }
    return record, pred, y_te, hist, out_dir


# ------------------------------------------------------------------- artifacts
def plot_outputs(out_dir: Path, target: str, y_te, pred, hist, window_s: int) -> None:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return

    fig, ax = plt.subplots(1, 2, figsize=(13, 4))
    ax[0].plot([h["epoch"] for h in hist], [h["train_mse"] for h in hist], label="train")
    ax[0].plot([h["epoch"] for h in hist], [h["val_mse"] for h in hist], label="validation")
    ax[0].set_xlabel("epoch"); ax[0].set_ylabel("MSE (normalised)")
    ax[0].set_title(f"{target}: training ({window_s} s window)"); ax[0].legend(); ax[0].grid(alpha=.3)

    n = min(1500, len(y_te))
    sl = slice(len(y_te) - n, len(y_te))
    ax[1].plot(y_te[sl], label="actual", lw=1)
    ax[1].plot(pred[sl], label="predicted", lw=1, alpha=.8)
    ax[1].set_xlabel(f"test window index (last {n} of {len(y_te):,})")
    ax[1].set_ylabel("W")
    ax[1].set_title("seq2point prediction"); ax[1].legend(); ax[1].grid(alpha=.3)
    fig.tight_layout(); fig.savefig(out_dir / "training_curve.png", dpi=130)

    fig2, ax2 = plt.subplots(figsize=(5.5, 5))
    ax2.scatter(y_te, pred, s=6, alpha=.35)
    lim = [0, max(float(y_te.max()), float(pred.max())) * 1.05 + 1]
    ax2.plot(lim, lim, "r--", lw=1, label="y = x")
    ax2.set_xlim(lim); ax2.set_ylim(lim)
    ax2.set_xlabel("actual W"); ax2.set_ylabel("predicted W")
    ax2.set_title(f"{target}: predicted vs actual (test)")
    ax2.legend(); ax2.grid(alpha=.3)
    fig2.tight_layout(); fig2.savefig(out_dir / "predictions.png", dpi=130)
    plt.close("all")


def write_target_readme(out_dir: Path, rec: dict) -> None:
    c, k, r = rec["test"]["cnn"], rec["test"]["baseline_constant"], rec["test"]["baseline_ridge"]
    lines = [
        f"# NILM model - {rec['target']} ({rec['arch']})",
        "",
        "Sequence-to-point power disaggregation: measured whole-home active power",
        f"(`mains_w`, {rec['block_seconds']} s blocks) over a {rec['window_seconds']} s window",
        "-> appliance power at the last block.",
        "",
        f"- target: `{rec['target']}` (sub-metered, measured)",
        f"- parameters: {rec['parameters']:,}",
        f"- windows: train {rec['windows']['train_used']:,} (of {rec['windows']['train']:,}), "
        f"val {rec['windows']['val']:,}, test {rec['windows']['test']:,}",
        f"- split: {rec['split']['policy']}",
        f"- seed: {rec['seed']}, epochs: {rec['epochs_run']}",
        "",
        "## Held-out test metrics",
        "",
        "| model | MAE W | RMSE W | R2 | ON precision | ON recall | ON F1 | kWh predicted |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, m in [("CNN", c), ("constant", k), ("ridge", r)]:
        lines.append(f"| {name} | {m['mae_w']:.2f} | {m['rmse_w']:.2f} | {m['r2']:.3f} | "
                     f"{m['on_off_precision']:.3f} | {m['on_off_recall']:.3f} | "
                     f"{m['on_off_f1']:.3f} | {m['energy_kwh_pred']:.3f} |")
    lines += [
        "",
        f"Actual energy on the evaluated test ends: {c['energy_kwh_actual']:.3f} kWh "
        f"over {c['evaluated_hours']:.2f} h; predicted energy error "
        f"{c['energy_error_pct']:+.2f} %.",
        "",
        "## Files",
        "`model.pt` (weights, architecture id, window, normalisation), `metrics.json`,",
        "`metadata.json`, `training_curve.png`, `predictions.png`.",
    ]
    (out_dir / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def refresh_summary() -> None:
    rows = []
    selection = []
    for path in sorted(MODELS.glob("*/metrics.json")):
        rec = json.loads(path.read_text(encoding="utf-8"))
        if ("validation" not in rec
                or "baseline_constant" not in rec["validation"]
                or "baseline_ridge" not in rec["validation"]):
            print(f"  note: skipping incomplete metrics file {path}")
            continue
        c, v = rec["test"]["cnn"], rec["validation"]
        row = {
            "target": rec["target"], "arch": rec["arch"],
            "window_seconds": rec["window_seconds"],
            "test_windows": rec["windows"]["test"],
            "val_mae_w": v["cnn"]["mae_w"],
            "mae_w": c["mae_w"], "rmse_w": c["rmse_w"], "r2": c["r2"],
            "on_f1": c["on_off_f1"], "on_precision": c["on_off_precision"],
            "on_recall": c["on_off_recall"],
            "energy_error_pct": c["energy_error_pct"],
            "const_mae_w": rec["test"]["baseline_constant"]["mae_w"],
            "ridge_mae_w": rec["test"]["baseline_ridge"]["mae_w"],
            "const_f1": rec["test"]["baseline_constant"]["on_off_f1"],
            "ridge_f1": rec["test"]["baseline_ridge"]["on_off_f1"],
            "val_const_mae_w": v["baseline_constant"]["mae_w"],
            "val_ridge_mae_w": v["baseline_ridge"]["mae_w"],
        }
        rows.append(row)

        # model selection uses VALIDATION ONLY (never the test split)
        selection.append((row["target"], f"{rec['arch']} (+{rec['window_seconds']} s)", "cnn",
                          v["cnn"]["mae_w"], row, rec))
        selection.append((row["target"], "ridge baseline", "ridge",
                          v["baseline_ridge"]["mae_w"], row, rec))
        selection.append((row["target"], "constant mean", "constant",
                          v["baseline_constant"]["mae_w"], row, rec))

    if not rows:
        return
    df = pd.DataFrame(rows).sort_values(["target", "arch"])
    COMPARISON.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(COMPARISON, index=False)

    sel_rows = []
    for target in sorted({s[0] for s in selection}):
        cands = [s for s in selection if s[0] == target]
        label, kind, val_mae, row, rec = min(cands, key=lambda s: s[3])[1:]
        if kind == "cnn":
            test_m, component = rec["test"]["cnn"], rec["arch"]
        elif kind == "ridge":
            test_m, component = rec["test"]["baseline_ridge"], "ridge"
        else:
            test_m, component = rec["test"]["baseline_constant"], "constant"
        sel_rows.append({
            "target": target, "selected_model": label, "component": component,
            "model_dir": rec.get("output", ""),
            "window_seconds": row["window_seconds"],
            "val_mae_w": val_mae,
            "test_mae_w": test_m["mae_w"], "test_rmse_w": test_m["rmse_w"],
            "test_r2": test_m["r2"], "test_on_f1": test_m["on_off_f1"],
            "test_energy_error_pct": test_m["energy_error_pct"],
            "test_windows": row["test_windows"],
            "beats_best_baseline": bool(
                kind == "cnn" and row["mae_w"] < min(row["const_mae_w"], row["ridge_mae_w"])),
        })
    sel_df = pd.DataFrame(sel_rows).sort_values("target")
    sel_df.to_csv(COMPARISON.with_name("nilm_model_selection.csv"), index=False)
    (ROOT / "config" / "nilm_selected_models.json").write_text(json.dumps({
        "selection_metric": "validation MAE (test never used)",
        "block_seconds": BLOCK_S,
        "on_threshold_w": ON_THRESHOLD_W,
        "models": {
            s["target"]: {
                "dir": s["model_dir"], "component": s["component"],
                "window_seconds": s["window_seconds"],
                "val_mae_w": s["val_mae_w"],
                "test_mae_w": s["test_mae_w"],
            } for s in sel_rows
        },
    }, indent=2), encoding="utf-8")

    lines = [
        "# NILM model report (measured iAWE data)",
        "",
        "Sequence-to-point models trained on measured whole-home active power with",
        "measured appliance sub-meters as targets. Generated by `scripts/train_cnn.py`.",
        "",
        "## Dataset and split",
        "",
        "- source: iAWE (Zenodo 24361973, CC BY 4.0), one home, 1 Hz native;",
        "  10 s block means with >=6 of 10 measured seconds per block;",
        "- input: `mains_w` only; targets: metered appliance channels;",
        "- windows: whole blocks inside one contiguous session;",
        "- split: whole sessions assigned chronologically 70/15/15; test never used",
        "  for tuning;",
        "- one home only: no cross-home generalisation can be shown.",
        "",
        "## Test-set comparison",
        "",
        "| target | arch | MAE W (CNN / const / ridge) | RMSE W | R2 | ON F1 (CNN / const / ridge) | energy error % |",
        "|---|---|---|---:|---:|---|---:|",
    ]
    for r in rows:
        lines.append(
            f"| {r['target']} | {r['arch']} | {r['mae_w']:.2f} / {r['const_mae_w']:.2f} / "
            f"{r['ridge_mae_w']:.2f} | {r['rmse_w']:.2f} | {r['r2']:.3f} | "
            f"{r['on_f1']:.3f} / {r['const_f1']:.3f} / {r['ridge_f1']:.3f} | "
            f"{r['energy_error_pct']:+.2f} |")
    lines += [
        "",
        "## Selected model per target (chosen on validation MAE only)",
        "",
        "| target | selected on validation | val MAE W | test MAE W | test RMSE W | test R2 | test ON F1 | energy err % | beats both baselines on test |",
        "|---|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for s in sel_rows:
        lines.append(
            f"| {s['target']} | {s['selected_model']} | {s['val_mae_w']:.2f} | "
            f"{s['test_mae_w']:.2f} | {s['test_rmse_w']:.2f} | {s['test_r2']:.3f} | "
            f"{s['test_on_f1']:.3f} | {s['test_energy_error_pct']:+.2f} | "
            f"{'yes' if s['beats_best_baseline'] else 'no'} |")
    lines += [
        "",
        "## How to read this",
        "",
        "- A low MAE can be dominated by long OFF stretches; ON/OFF F1 and the",
        "  per-class precision/recall in each model's `metrics.json` say whether the",
        "  appliance state is actually detected.",
        "- R2 compares to predicting the test mean; it is not a disaggregation score.",
        "- Energy error is computed on the evaluated window ends with their stride",
        "  weight, so it reflects the sampled test support, not whole-year energy.",
        "- Targets where the appliance is ON for ~100 % of its metered period have",
        "  trivial ON/OFF F1; power MAE is the meaningful number there.",
        "- Model selection used validation MAE across every architecture and both",
        "  baselines. The test split was evaluated only after that choice, once.",
        "",
        "## Trained targets",
        "",
        "| target | status | source |",
        "|---|---|---|",
        "| fridge_w, air_conditioner_w, air_conditioner_m5_w, laptop_computer_w, television_w | trained | measured iAWE aggregate |",
        "| water_filter_w | trained | measured iAWE aggregate |",
        "| fan_power_w, bulb_power_w, fan_count, bulb_count | trained | synthetic (see reports/fan_bulb_data_report.md) |",
        "",
        "## Still unsupported",
        "",
        "| requested target | status | reason |",
        "|---|---|---|",
        "| heater | not trained | no heater sub-meter in iAWE |",
        "| motor | not trained | water-motor meter has only ~27 usable blocks and sentinel spikes |",
        "| washing machine | not trained | only ~123 usable windows after honest segment split |",
        "| iron | not trained | only ~46 usable windows |",
        "| kitchen outlets | not trained | only ~189 usable windows |",
        "",
        "Training those needs synchronized aggregate + appliance measurements from",
        "the actual installation, 1 Hz or faster, with a metered channel per target.",
    ]
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nupdated {REPORT} and {COMPARISON}")


# ------------------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", type=Path, default=DATA)
    ap.add_argument("--targets", nargs="+", required=True)
    ap.add_argument("--arch", choices=["seq2point", "gru"], default="seq2point")
    ap.add_argument("--window", type=int, default=18, help="window in 10 s blocks")
    ap.add_argument("--stride", type=int, default=6, help="stride in 10 s blocks")
    ap.add_argument("--epochs", type=int, default=30)
    ap.add_argument("--patience", type=int, default=6)
    ap.add_argument("--batch-size", type=int, default=128)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--max-train-windows", type=int, default=20_000)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    import torch
    import torch.nn as nn

    df = load_table(args.data)
    missing = [t for t in args.targets if t not in df.columns]
    if missing:
        raise SystemExit(f"targets not in the table: {missing}")
    torch.manual_seed(args.seed)
    np.random.seed(args.seed)

    for target in args.targets:
        print(f"\n=== {target} ({args.arch}) ===")
        t0 = time.time()
        rec, pred, y_te, hist, out_dir = train_one(df, target, args, torch, nn)
        rec["train_seconds"] = round(time.time() - t0, 1)
        rec["software"] = {
            "python": platform.python_version(),
            "torch": torch.__version__,
            "numpy": np.__version__,
            "pandas": pd.__version__,
        }
        rec["targets_all"] = [target]
        rec["feature_order"] = ["mains_w window, oldest -> newest"]
        rec["output"] = str(out_dir.relative_to(ROOT)).replace("\\", "/")
        (out_dir / "metrics.json").write_text(json.dumps(rec, indent=2), encoding="utf-8")
        (out_dir / "metadata.json").write_text(json.dumps({
            "model": f"{args.arch}_nilm",
            "arch": args.arch,
            "framework": f"pytorch {torch.__version__} (CPU)",
            "target": target,
            "targets_all": [target],
            "feature_order": ["mains_w window, oldest -> newest"],
            "aggregate_input": "mains_w (whole-home active power, measured)",
            "block_seconds": BLOCK_S,
            "window_blocks": args.window,
            "window_seconds": args.window * BLOCK_S,
            "stride_blocks": args.stride,
            "normalisation": rec["normalisation"],
            "on_threshold_w": ON_THRESHOLD_W,
            "seed": args.seed,
            "not_trainable_from_source": {
                "heater_w": "no heater sub-meter in iAWE",
                "water_motor_w": "meter has ~27 usable 10 s blocks and sentinel spikes",
                "washing_machine_w": "only ~123 usable windows after honest segment split",
                "iron_w": "only ~46 usable windows",
                "kitchen_outlets_w": "only ~189 usable windows",
            },
            "synthetic_targets": {
                "fan_power_w": "synthetic fan load (see reports/fan_bulb_data_report.md)",
                "bulb_power_w": "synthetic bulb load (see reports/fan_bulb_data_report.md)",
                "fan_count": "synthetic count (see reports/fan_bulb_data_report.md)",
                "bulb_count": "synthetic count (see reports/fan_bulb_data_report.md)",
            },
        }, indent=2), encoding="utf-8")

        plot_outputs(out_dir, target, y_te, pred, hist, args.window * BLOCK_S)
        write_target_readme(out_dir, rec)

        c = rec["test"]["cnn"]
        v = rec["validation"]["cnn"]
        print(f"  {target}: val MAE {v['mae_w']:.2f} W  |  test MAE {c['mae_w']:.2f} W  "
              f"RMSE {c['rmse_w']:.2f} W  "
              f"R2 {c['r2']:.3f}  ON F1 {c['on_off_f1']:.3f}  "
              f"energy err {c['energy_error_pct']:+.1f}%  ({rec['train_seconds']:.0f}s)")

    refresh_summary()


if __name__ == "__main__":
    main()
