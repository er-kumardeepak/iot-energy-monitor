"""Stage 10 - reusable inference API for the VOLTIX.AI dashboard.

    from scripts.predict import NILMPredictor
    nilm = NILMPredictor()                       # loads the selected best model
    result = nilm.predict(recent_meter_rows)     # last 30 s of 1 Hz readings

`recent_meter_rows` is a DataFrame with one row per meter reading, oldest first,
containing at least the columns listed in `REQUIRED_COLUMNS`. The final row is
the current sample; earlier rows supply the delta / rolling history.

Returns a plain dict, safe to JSON-serialize into the dashboard.
ML output here is advisory only and is NOT connected to overload protection.
"""

from __future__ import annotations

import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CFG = json.loads((ROOT / "config" / "model_features.json").read_text(encoding="utf-8"))
MODEL_DIR = ROOT / "models" / "best_model"

REQUIRED_COLUMNS = [
    "voltage_v", "current_a", "active_power_w", "apparent_power_va",
    "reactive_power_var", "power_factor", "current_thd", "voltage_thd",
]

HARMONIC_COLUMNS = [
    f"current_harmonic_{h}_a" for h in range(3, 30, 2)
] + [f"voltage_harmonic_{h}_v" for h in range(3, 30, 2)]


def _add_features(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    if "timestamp_s" not in df:
        df["timestamp_s"] = np.arange(len(df), dtype=float)  # assume 1 Hz
    for col, name in [
        ("active_power_w", "d_power_w"),
        ("current_a", "d_current_a"),
        ("reactive_power_var", "d_reactive_var"),
    ]:
        df[name] = df[col].diff()
    df["prev_power_w"] = df["active_power_w"].shift(1)
    df["prev_current_a"] = df["current_a"].shift(1)
    df["prev_voltage_v"] = df["voltage_v"].shift(1)
    df["prev_power_factor"] = df["power_factor"].shift(1)
    t = pd.to_timedelta(df["timestamp_s"], unit="s")
    s = pd.Series(df["active_power_w"].to_numpy(), index=t)
    for w in ("5s", "10s", "30s"):
        df[f"p_roll_mean_{w}"] = s.rolling(w, min_periods=1).mean().to_numpy()
    df["p_roll_std_10s"] = s.rolling("10s", min_periods=2).std().to_numpy()
    df["p_roll_min_30s"] = s.rolling("30s", min_periods=1).min().to_numpy()
    df["p_roll_max_30s"] = s.rolling("30s", min_periods=1).max().to_numpy()
    return df


class NILMPredictor:
    def __init__(self, model: str = "best"):
        meta = json.loads((MODEL_DIR / "metadata.json").read_text(encoding="utf-8"))
        self.kind = meta["model"]
        self.classes = meta["classes"]
        self.cls_features = meta["feature_order"]
        self.reg_features = meta["regressor_feature_order"]
        if self.kind == "xgboost":
            import xgboost as xgb

            self.clf = xgb.XGBClassifier()
            self.clf.load_model(MODEL_DIR / "category_classifier.json")
            self.reg = xgb.XGBRegressor()
            self.reg.load_model(MODEL_DIR / "power_regressor.json")
        else:
            self.clf = joblib.load(MODEL_DIR / "category_classifier.joblib")
            self.reg = joblib.load(MODEL_DIR / "power_regressor.joblib")

    @staticmethod
    def validate(df: pd.DataFrame) -> pd.DataFrame:
        missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
        if missing:
            raise ValueError(f"missing required meter columns: {missing}")
        df = df.copy()
        if "timestamp_s" in df and not df["timestamp_s"].is_monotonic_increasing:
            raise ValueError(
                "rows must be one continuous session in time order; "
                "feed a single metre stream, not rows from different recordings")
        for c in HARMONIC_COLUMNS:
            if c not in df:
                df[c] = 0.0
        return df

    def predict(self, recent: pd.DataFrame) -> dict:
        df = self.validate(recent)
        feats = _add_features(df)
        last = feats.iloc[[-1]].fillna(0.0)
        xc = last[self.cls_features].to_numpy(np.float32)
        xr = last[self.reg_features].to_numpy(np.float32)

        probs = self.clf.predict_proba(xc)[0]
        code = int(np.argmax(probs))
        power = float(max(self.reg.predict(xr)[0], 0.0))
        meter_power = float(last["active_power_w"].iloc[0])

        return {
            "appliance_category": self.classes[code],
            "appliance_confidence": round(float(probs[code]), 4),
            "appliance_probabilities": {
                name: round(float(p), 4) for name, p in zip(self.classes, probs)
            },
            "estimated_appliance_power_w": round(power, 2),
            "meter_active_power_w": round(meter_power, 2),
            "unclassified_power_w": round(max(meter_power - power, 0.0), 2),
            "model": self.kind,
            "note": "single-appliance model; fan/bulb counts unavailable in training data",
        }


if __name__ == "__main__":
    df = pd.read_csv(ROOT / "dataset" / "processed" / "train_ready.csv")
    rid = df["recording_id"].iloc[0]
    sample = df[df["recording_id"] == rid].head(40)
    out = NILMPredictor().predict(sample)
    print(json.dumps(out, indent=2))
