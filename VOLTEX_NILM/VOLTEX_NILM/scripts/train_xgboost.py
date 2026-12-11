"""Stage 6 - XGBoost models on the identical split used by Random Forest."""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    r2_score,
)
from xgboost import XGBClassifier, XGBRegressor

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "dataset" / "processed" / "train_ready.csv"
CFG = json.loads((ROOT / "config" / "model_features.json").read_text(encoding="utf-8"))
OUT = ROOT / "models" / "xgboost"
OUT.mkdir(parents=True, exist_ok=True)


def main() -> None:
    df = pd.read_csv(DATA)
    parts = {n: df[df["split"] == n] for n in ("train", "val", "test")}

    feats = CFG["classifier"]["features"]
    X = {k: v[feats].to_numpy(np.float32) for k, v in parts.items()}
    y_cat = {k: v["appliance_code"].to_numpy() for k, v in parts.items()}
    y_on = {k: v["appliance_on"].to_numpy() for k, v in parts.items()}

    rfeats = CFG["regressor"]["features"]
    Xr = {k: v[rfeats].to_numpy(np.float32) for k, v in parts.items()}
    y_pow = {k: v["active_power_w"].to_numpy(np.float32) for k, v in parts.items()}

    labels = CFG["classifier"]["classes"]

    clf = XGBClassifier(
        n_estimators=600, learning_rate=0.06, max_depth=6, subsample=0.9,
        colsample_bytree=0.8, objective="multi:softprob", num_class=len(labels),
        tree_method="hist", early_stopping_rounds=40, eval_metric="mlogloss",
        n_jobs=-1, random_state=42,
    )
    t0 = time.perf_counter()
    clf.fit(X["train"], y_cat["train"], eval_set=[(X["val"], y_cat["val"])], verbose=False)
    clf_time = time.perf_counter() - t0

    on_clf = XGBClassifier(
        n_estimators=300, learning_rate=0.06, max_depth=5, tree_method="hist",
        early_stopping_rounds=40, eval_metric="logloss", n_jobs=-1, random_state=42,
    )
    on_clf.fit(X["train"], y_on["train"], eval_set=[(X["val"], y_on["val"])], verbose=False)

    reg = XGBRegressor(
        n_estimators=700, learning_rate=0.05, max_depth=7, subsample=0.9,
        colsample_bytree=0.8, tree_method="hist", early_stopping_rounds=40,
        eval_metric="rmse", n_jobs=-1, random_state=42,
    )
    t0 = time.perf_counter()
    reg.fit(Xr["train"], y_pow["train"], eval_set=[(Xr["val"], y_pow["val"])], verbose=False)
    reg_time = time.perf_counter() - t0

    pred = clf.predict(X["test"])
    pred_on = on_clf.predict(X["test"])
    pred_pow = np.clip(reg.predict(Xr["test"]), 0, None)

    per_class = {}
    for c in np.unique(y_cat["test"]):
        mask = y_cat["test"] == c
        per_class[labels[int(c)]] = {
            "mae": float(np.mean(np.abs(pred[mask] - y_cat["test"][mask]))),
            "acc": float(np.mean(pred[mask] == y_cat["test"][mask])),
        }

    metrics = {
        "model": "xgboost",
        "train_time_s": round(clf_time + reg_time, 2),
        "classifier": {
            "accuracy": float(accuracy_score(y_cat["test"], pred)),
            "macro_f1": float(f1_score(y_cat["test"], pred, average="macro")),
            "count_mae": float(mean_absolute_error(y_cat["test"], pred)),
            "val_accuracy": float(accuracy_score(y_cat["val"], clf.predict(X["val"]))),
            "best_iteration": int(getattr(clf, "best_iteration", 0) or 0),
            "per_class": per_class,
            "report": classification_report(
                y_cat["test"], pred, target_names=labels, zero_division=0, output_dict=True),
        },
        "appliance_on": {
            "accuracy": float(accuracy_score(y_on["test"], pred_on)),
            "macro_f1": float(f1_score(y_on["test"], pred_on, average="macro")),
        },
        "regressor": {
            "mae_w": float(mean_absolute_error(y_pow["test"], pred_pow)),
            "rmse_w": float(np.sqrt(mean_squared_error(y_pow["test"], pred_pow))),
            "r2": float(r2_score(y_pow["test"], pred_pow)),
            "mae_w_by_category": {
                labels[c]: float(np.mean(np.abs(pred_pow[y_cat["test"] == c] - y_pow["test"][y_cat["test"] == c])))
                for c in np.unique(y_cat["test"])
            },
            "target": "active_power_w (single appliance)",
        },
    }

    clf.save_model(OUT / "category_classifier.json")
    on_clf.save_model(OUT / "status_classifier.json")
    reg.save_model(OUT / "power_regressor.json")
    (OUT / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    (OUT / "metadata.json").write_text(json.dumps({
        "feature_order": feats,
        "regressor_feature_order": rfeats,
        "classes": labels,
        "format": "xgboost json (portable, loads on Raspberry Pi with xgboost pip)",
    }, indent=2), encoding="utf-8")
    np.save(OUT / "test_confusion_matrix.npy",
            confusion_matrix(y_cat["test"], pred, labels=np.arange(len(labels))))

    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
