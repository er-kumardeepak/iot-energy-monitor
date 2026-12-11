"""Stage 9 - compare Random Forest vs XGBoost on the identical held-out test split.

Outputs:
  reports/model_comparison.csv
  reports/graphs/eval_confusion_matrix_<model>.png
  reports/graphs/eval_power_pred_vs_actual_<model>.png
  reports/graphs/eval_per_class_accuracy.png
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import joblib
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    precision_recall_fscore_support,
    r2_score,
)

ROOT = Path(__file__).resolve().parents[1]
CFG = json.loads((ROOT / "config" / "model_features.json").read_text(encoding="utf-8"))
GRAPHS = ROOT / "reports" / "graphs"
GRAPHS.mkdir(parents=True, exist_ok=True)


def load_rf():
    d = ROOT / "models" / "random_forest"
    return (
        joblib.load(d / "category_classifier.joblib"),
        joblib.load(d / "power_regressor.joblib"),
        sum(f.stat().st_size for f in d.glob("*.joblib")),
    )


def load_xgb():
    import xgboost as xgb

    d = ROOT / "models" / "xgboost"
    clf = xgb.XGBClassifier()
    clf.load_model(d / "category_classifier.json")
    reg = xgb.XGBRegressor()
    reg.load_model(d / "power_regressor.json")
    return clf, reg, sum(f.stat().st_size for f in d.glob("*.json"))


def latency_ms(model, X: np.ndarray, n: int = 300) -> float:
    """Single-row (real-time) inference latency in milliseconds."""
    row = X[:1]
    model.predict(row)
    t0 = time.perf_counter()
    for _ in range(n):
        model.predict(row)
    return (time.perf_counter() - t0) / n * 1000


def main() -> None:
    df = pd.read_csv(ROOT / "dataset" / "processed" / "train_ready.csv")
    test = df[df["split"] == "test"]
    feats, rfeats = CFG["classifier"]["features"], CFG["regressor"]["features"]
    labels = CFG["classifier"]["classes"]
    X = test[feats].to_numpy(np.float32)
    Xr = test[rfeats].to_numpy(np.float32)
    y = test["appliance_code"].to_numpy()
    yp = test["active_power_w"].to_numpy(np.float32)

    rows, preds = [], {}
    for name, loader in (("random_forest", load_rf), ("xgboost", load_xgb)):
        clf, reg, size = loader()
        t0 = time.perf_counter()
        pc = clf.predict(X)
        lat_c = latency_ms(clf, X)
        pw = np.clip(reg.predict(Xr), 0, None)
        lat_r = latency_ms(reg, Xr)
        prec, rec, f1, _ = precision_recall_fscore_support(
            y, pc, average="macro", zero_division=0)

        metrics = json.loads((ROOT / "models" / name / "metrics.json").read_text(encoding="utf-8"))
        rows.append({
            "model": name,
            "cls_accuracy": accuracy_score(y, pc),
            "cls_macro_f1": f1_score(y, pc, average="macro"),
            "cls_count_mae": mean_absolute_error(y, pc),
            "cls_precision_macro": prec,
            "cls_recall_macro": rec,
            "power_mae_w": mean_absolute_error(yp, pw),
            "power_rmse_w": np.sqrt(mean_squared_error(yp, pw)),
            "power_r2": r2_score(yp, pw),
            "on_accuracy": metrics["appliance_on"]["accuracy"],
            "train_time_s": metrics["train_time_s"],
            "infer_latency_classifier_ms": lat_c,
            "infer_latency_regressor_ms": lat_r,
            "model_size_bytes": int(size),
        })
        preds[name] = (pc, pw)

        cm = confusion_matrix(y, pc, labels=np.arange(len(labels)))
        fig, ax = plt.subplots(figsize=(7.5, 6.5))
        im = ax.imshow(cm, cmap="Blues")
        ax.set_xticks(range(len(labels)), labels, rotation=40, ha="right")
        ax.set_yticks(range(len(labels)), labels)
        for i in range(cm.shape[0]):
            for j in range(cm.shape[1]):
                if cm[i, j]:
                    ax.text(j, i, cm[i, j], ha="center", va="center",
                            color="white" if cm[i, j] > cm.max() / 2 else "black", fontsize=8)
        ax.set_xlabel("Predicted")
        ax.set_ylabel("Actual")
        ax.set_title(f"{name}: appliance category confusion matrix (test)")
        fig.colorbar(im, shrink=0.8)
        fig.tight_layout()
        fig.savefig(GRAPHS / f"eval_confusion_matrix_{name}.png", dpi=160)
        plt.close(fig)

        fig, ax = plt.subplots(figsize=(6.4, 6))
        ax.scatter(yp, pw, s=6, alpha=0.35, edgecolors="none")
        lim = [0, max(yp.max(), pw.max()) * 1.05]
        ax.plot(lim, lim, "r--", lw=1, label="ideal")
        ax.set_xlim(lim)
        ax.set_ylim(lim)
        ax.set_xlabel("Measured active power (W)")
        ax.set_ylabel("Predicted active power (W)")
        ax.set_title(f"{name}: power estimate (test MAE {mean_absolute_error(yp, pw):.1f} W)")
        ax.legend()
        ax.grid(alpha=0.3)
        fig.tight_layout()
        fig.savefig(GRAPHS / f"eval_power_pred_vs_actual_{name}.png", dpi=160)
        plt.close(fig)

    comp = pd.DataFrame(rows)
    comp.to_csv(ROOT / "reports" / "model_comparison.csv", index=False)

    fig, ax = plt.subplots(figsize=(9, 4.5))
    width = 0.38
    xpos = np.arange(len(labels))
    for k, (name, (pc, _)) in enumerate(preds.items()):
        accs = [float(np.mean(pc[y == c] == y[y == c])) if np.any(y == c) else 0 for c in range(len(labels))]
        ax.bar(xpos + (k - 0.5) * width, accs, width, label=name)
    ax.set_xticks(xpos, labels, rotation=30, ha="right")
    ax.set_ylabel("Accuracy")
    ax.set_ylim(0, 1.05)
    ax.set_title("Per-category accuracy on held-out devices")
    ax.legend()
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(GRAPHS / "eval_per_class_accuracy.png", dpi=160)
    plt.close(fig)

    print(comp.to_string(index=False))
    select_best(comp)


def select_best(comp: pd.DataFrame) -> None:
    """Stage 10 - copy the winner into models/best_model with full metadata."""
    import shutil

    ranked = comp.sort_values(
        ["cls_macro_f1", "power_r2", "infer_latency_classifier_ms"],
        ascending=[False, False, True],
    )
    best = ranked.iloc[0]["model"]
    src = ROOT / "models" / best
    dst = ROOT / "models" / "best_model"
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    for f in src.iterdir():
        if f.is_file():
            shutil.copy2(f, dst / f.name)
    meta = json.loads((src / "metadata.json").read_text(encoding="utf-8"))
    meta["model"] = best
    meta["selection_reason"] = (
        "highest macro-F1 on held-out devices, then best power R2, then lowest latency")
    meta["deployment"] = "Raspberry Pi 4, CPU inference via scripts/predict.py"
    (dst / "metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    summary = comp[["model", "cls_accuracy", "cls_macro_f1", "power_mae_w",
                    "infer_latency_classifier_ms", "model_size_bytes"]]
    (ROOT / "reports" / "best_model_selection.md").write_text(
        "# Stage 10 - model selection\n\n"
        f"Selected: **{best}**\n\n```\n{summary.to_string(index=False)}\n```\n\n"
        "Criterion: macro-F1 on devices never seen in training, then power R2,\n"
        "then single-row inference latency (Raspberry Pi 4 target).\n",
        encoding="utf-8")
    print(f"best model: {best}")


if __name__ == "__main__":
    main()
