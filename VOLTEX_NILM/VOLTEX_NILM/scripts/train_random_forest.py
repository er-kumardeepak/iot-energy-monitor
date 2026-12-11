"""Stage 5 - Random Forest baseline (classifier + regressors).

Trains on the leakage-free device-level split produced by scripts/preprocess.py.

Targets actually supported by ground truth:
  classifier : appliance_category (7 classes)
  regressor  : active_power_w  (the single appliance's own measured power)
  classifier : appliance_on   (on vs standby)

Saves models in models/random_forest/ and metrics in models/random_forest/metrics.json
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    r2_score,
)

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "dataset" / "processed" / "train_ready.csv"
CFG = json.loads((ROOT / "config" / "model_features.json").read_text(encoding="utf-8"))
OUT = ROOT / "models" / "random_forest"
OUT.mkdir(parents=True, exist_ok=True)


def split(df: pd.DataFrame):
    d = {}
    for name in ("train", "val", "test"):
        part = df[df["split"] == name]
        d[name] = part
    return d


def main() -> None:
    df = pd.read_csv(DATA)
    parts = split(df)

    feats = CFG["classifier"]["features"]
    X = {k: v[feats].to_numpy(np.float32) for k, v in parts.items()}
    y_cat = {k: v["appliance_code"].to_numpy() for k, v in parts.items()}
    y_on = {k: v["appliance_on"].to_numpy() for k, v in parts.items()}

    rfeats = CFG["regressor"]["features"]
    Xr = {k: v[rfeats].to_numpy(np.float32) for k, v in parts.items()}
    y_pow = {k: v["active_power_w"].to_numpy(np.float32) for k, v in parts.items()}

    clf = RandomForestClassifier(
        n_estimators=300, min_samples_leaf=2, max_features="sqrt",
        class_weight="balanced_subsample", n_jobs=-1, random_state=42,
    )
    t0 = time.perf_counter()
    clf.fit(X["train"], y_cat["train"])
    clf_time = time.perf_counter() - t0

    on_clf = RandomForestClassifier(
        n_estimators=200, min_samples_leaf=2, class_weight="balanced",
        n_jobs=-1, random_state=42,
    )
    on_clf.fit(X["train"], y_on["train"])

    reg = RandomForestRegressor(
        n_estimators=300, min_samples_leaf=2, max_features=0.5,
        n_jobs=-1, random_state=42,
    )
    t0 = time.perf_counter()
    reg.fit(Xr["train"], y_pow["train"])
    reg_time = time.perf_counter() - t0

    classes = clf.classes_
    labels = CFG["classifier"]["classes"]
    pred = clf.predict(X["test"])
    pred_on = on_clf.predict(X["test"])
    pred_pow = np.clip(reg.predict(Xr["test"]), 0, None)

    per_class = {}
    for code, name in zip(classes, [labels[c] for c in classes]):
        m = y_cat["test"] == code
        per_class[name] = {
            "mae": float(np.mean(np.abs(pred[m] - y_cat["test"][m]))),
            "acc": float(np.mean(pred[m] == y_cat["test"][m])),
        }

    test_power_mae_class = {
        labels[c]: float(np.mean(np.abs(
            pred_pow[y_cat["test"] == c] - y_pow["test"][y_cat["test"] == c])))
        for c in classes
    }

    metrics = {
        "model": "random_forest",
        "train_time_s": round(clf_time + reg_time, 2),
        "classifier": {
            "accuracy": float(accuracy_score(y_cat["test"], pred)),
            "macro_f1": float(f1_score(y_cat["test"], pred, average="macro")),
            "count_mae": float(mean_absolute_error(y_cat["test"], pred)),
            "val_accuracy": float(accuracy_score(y_cat["val"], clf.predict(X["val"]))),
            "per_class": per_class,
            "report": classification_report(
                y_cat["test"], pred, target_names=[labels[c] for c in classes],
                zero_division=0, output_dict=True,
            ),
        },
        "appliance_on": {
            "accuracy": float(accuracy_score(y_on["test"], pred_on)),
            "macro_f1": float(f1_score(y_on["test"], pred_on, average="macro")),
        },
        "regressor": {
            "mae_w": float(mean_absolute_error(y_pow["test"], pred_pow)),
            "rmse_w": float(np.sqrt(mean_squared_error(y_pow["test"], pred_pow))),
            "r2": float(r2_score(y_pow["test"], pred_pow)),
            "mae_w_by_category": test_power_mae_class,
            "target": "active_power_w (single appliance)",
        },
    }

    joblib.dump(clf, OUT / "category_classifier.joblib")
    joblib.dump(reg, OUT / "power_regressor.joblib")
    joblib.dump(on_clf, OUT / "status_classifier.joblib")
    (OUT / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    (OUT / "metadata.json").write_text(json.dumps({
        "feature_order": feats,
        "regressor_feature_order": rfeats,
        "classes": labels,
        "trained_on": "dataset/processed/train_ready.csv",
        "split": "device-grouped 70/15/15",
        "input": "one aggregate meter reading + last 30 s history",
        "output": "appliance category, on/off, appliance active power (W)",
    }, indent=2), encoding="utf-8")

    np.save(OUT / "test_confusion_matrix.npy", confusion_matrix(y_cat["test"], pred, labels=classes))
    print(json.dumps({k: v for k, v in metrics.items() if k != "classifier"}, indent=2))
    print("test accuracy", metrics["classifier"]["accuracy"])


if __name__ == "__main__":
    main()
