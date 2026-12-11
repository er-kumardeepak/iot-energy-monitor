"""Dataset integration & refined ML prediction service for Voltix AI."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import joblib
import numpy as np
import pandas as pd

from nilm_features import build_refined_features, dataframe_from_db_readings

PROJECT_ROOT = Path(__file__).resolve().parent
DATASET_DIR = PROJECT_ROOT / "dataset"
MODELS_DIR = PROJECT_ROOT / "models"


class NilmDatasetService:
    """Manages dataset access, refined NILM inference, load forecasting, and model reports."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._df_cache: Optional[pd.DataFrame] = None
        self._nilm_bundle: Optional[Dict[str, Any]] = None
        self._forecast_bundle: Optional[Dict[str, Any]] = None
        self._anomaly_bundle: Optional[Dict[str, Any]] = None
        self._plugload_bundle: Optional[Dict[str, Any]] = None
        self.load_models()

    def load_models(self) -> None:
        with self._lock:
            nilm_path = MODELS_DIR / "nilm_refined_bundle.joblib"
            fc_path = MODELS_DIR / "forecast_refined_bundle.joblib"
            anom_path = MODELS_DIR / "anomaly_refined_bundle.joblib"
            plug_path = MODELS_DIR / "plugload_classifier_bundle.joblib"
            for attr, path in (
                ("_nilm_bundle", nilm_path),
                ("_forecast_bundle", fc_path),
                ("_anomaly_bundle", anom_path),
                ("_plugload_bundle", plug_path),
            ):
                try:
                    setattr(self, attr, joblib.load(path) if path.exists() else None)
                except Exception as exc:
                    setattr(self, attr, None)
                    print(f"[NILM] Failed to load {path.name}: {exc}")

    @property
    def models_ready(self) -> bool:
        return self._nilm_bundle is not None and self._forecast_bundle is not None

    def _get_dataset_df(self) -> pd.DataFrame:
        with self._lock:
            if self._df_cache is None:
                csv_path = DATASET_DIR / "nilm_full.csv"
                if not csv_path.exists():
                    return pd.DataFrame()
                df = pd.read_csv(csv_path)
                df = df.sort_values("timestamp_ms", kind="mergesort").reset_index(drop=True)
                self._df_cache = df
            return self._df_cache

    def get_dataset_summary(self) -> Dict[str, Any]:
        manifest_path = DATASET_DIR / "nilm_manifest.json"
        summary_path = DATASET_DIR / "nilm_appliance_summary.csv"
        events_path = DATASET_DIR / "nilm_events.csv"

        manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
        appliances = pd.read_csv(summary_path).to_dict(orient="records") if summary_path.exists() else []
        events = []
        if events_path.exists():
            ev_df = pd.read_csv(events_path)
            for idx, row in ev_df.iterrows():
                rec = row.to_dict()
                rec["event_id"] = int(idx)
                events.append(rec)

        df = self._get_dataset_df()
        stats: Dict[str, Any] = {}
        if len(df) > 0:
            stats = {
                "rows": int(len(df)),
                "start_iso": str(df["timestamp_iso"].iloc[0]),
                "end_iso": str(df["timestamp_iso"].iloc[-1]),
                "mean_kw": round(float(df["aggregate_kw"].mean()), 3),
                "peak_kw": round(float(df["aggregate_kw"].max()), 3),
                "min_kw": round(float(df["aggregate_kw"].min()), 3),
                "mean_voltage_v": round(float(df["aggregate_voltage_v"].mean()), 2),
                "mean_pf": round(float(df["aggregate_pf"].mean()), 3),
                "total_kwh": round(float(df["aggregate_kw"].sum() * (manifest.get("sampling_interval_s", 60.0) / 3600.0)), 2),
                "days": int(round(float(manifest.get("duration_days", 30.0)))),
            }

        return {
            "available": len(df) > 0,
            "manifest": manifest,
            "stats": stats,
            "appliances": appliances,
            "events": events,
            "models_ready": self.models_ready,
        }

    def get_model_comparison(self) -> Dict[str, Any]:
        base_path = DATASET_DIR / "baseline_report.json"
        ref_path = MODELS_DIR / "refined_report.json"

        baseline = json.loads(base_path.read_text()) if base_path.exists() else None
        refined = json.loads(ref_path.read_text()) if ref_path.exists() else None

        per_app_comparison: List[Dict[str, Any]] = []
        if refined:
            base_map = {
                r["appliance"]: r for r in (baseline.get("per_appliance", []) if baseline else [])
            }
            for r in refined.get("per_appliance", []):
                slug = r["appliance"]
                b = base_map.get(slug, {})
                b_mae = b.get("mae_kw")
                b_f1 = b.get("state_f1")
                r_mae = r.get("mae_kw")
                r_f1 = r.get("state_f1")
                mae_impr = (
                    round((b_mae - r_mae) / b_mae * 100.0, 1)
                    if isinstance(b_mae, (int, float)) and b_mae > 0 and isinstance(r_mae, (int, float))
                    else None
                )
                f1_delta = (
                    round(r_f1 - b_f1, 4)
                    if isinstance(b_f1, (int, float)) and isinstance(r_f1, (int, float))
                    else None
                )
                per_app_comparison.append(
                    {
                        "appliance": slug,
                        "baseline_mae_kw": b_mae,
                        "refined_mae_kw": r_mae,
                        "mae_improvement_pct": mae_impr,
                        "baseline_state_f1": b_f1,
                        "refined_state_f1": r_f1,
                        "f1_delta": f1_delta,
                        "refined_precision": r.get("state_precision"),
                        "refined_recall": r.get("state_recall"),
                        "threshold": r.get("threshold"),
                        "gate_mode": r.get("gate_mode"),
                        "on_share_test_pct": r.get("on_share_test_pct"),
                    }
                )

        return {
            "models_ready": self.models_ready,
            "baseline": baseline,
            "refined": refined,
            "per_appliance_comparison": per_app_comparison,
        }

    def predict_features(self, X: pd.DataFrame) -> Dict[str, Any]:
        """Run NILM disaggregation, load forecast, and anomaly scoring on feature matrix X."""
        if len(X) == 0:
            return {"appliances": [], "pred_kw": {}, "pred_prob": {}, "pred_state": {}, "forecast": [], "anomaly_flags": []}

        nilm = self._nilm_bundle
        fc = self._forecast_bundle
        anom = self._anomaly_bundle

        pred_kw: Dict[str, np.ndarray] = {}
        pred_prob: Dict[str, np.ndarray] = {}
        pred_state: Dict[str, np.ndarray] = {}

        if nilm is not None:
            feat_cols = nilm["feature_names"]
            X_in = X[feat_cols].fillna(0.0).to_numpy(dtype=np.float32)
            for slug in nilm["slugs"]:
                cap = nilm["max_caps"].get(slug, 5.0)
                raw = np.clip(nilm["regressors"][slug].predict(X_in), 0.0, cap)
                clf = nilm["classifiers"].get(slug)
                if clf is None:
                    const_val = int(nilm["always_const"].get(slug, 0))
                    st = np.full(len(X_in), const_val, dtype=int)
                    probs = np.full(len(X_in), float(const_val), dtype=float)
                    kw_out = raw
                else:
                    probs = clf.predict_proba(X_in)[:, 1]
                    tau = float(nilm["thresholds"].get(slug, 0.5))
                    st = (probs >= tau).astype(int)
                    mode = nilm["gate_modes"].get(slug, "unconditional")
                    if mode == "hard_gate":
                        kw_out = raw * st
                    elif mode == "soft_gate":
                        kw_out = raw * np.where(probs >= tau, 1.0, probs)
                    else:
                        kw_out = raw

                pred_kw[slug] = kw_out
                pred_prob[slug] = probs
                pred_state[slug] = st

        forecast_last: List[Dict[str, Any]] = []
        if fc is not None:
            X_fc = X[fc["feature_names"]].iloc[[-1]].fillna(0.0).to_numpy(dtype=np.float32)
            for h in fc["horizons_min"]:
                y_hat = max(0.0, float(fc["models"][h].predict(X_fc)[0]))
                q_lo = float(fc["q05_residuals"].get(h, -0.2))
                q_hi = float(fc["q95_residuals"].get(h, 0.2))
                forecast_last.append(
                    {
                        "horizon_min": int(h),
                        "predicted_kw": round(y_hat, 3),
                        "lower_bound": round(max(0.0, y_hat + q_lo), 3),
                        "upper_bound": round(max(y_hat, y_hat + q_hi), 3),
                    }
                )

        anomaly_flags: List[bool] = [False] * len(X)
        anomaly_scores: List[float] = [0.0] * len(X)
        if anom is not None:
            X_an = X[anom["feature_names"]].fillna(0.0)
            X_scaled = anom["scaler"].transform(X_an)
            preds = anom["model"].predict(X_scaled)
            dec = anom["model"].decision_function(X_scaled)
            anomaly_flags = [bool(p == -1) for p in preds]
            anomaly_scores = [round(float(d), 4) for d in dec]

        return {
            "slugs": nilm["slugs"] if nilm else [],
            "pred_kw": pred_kw,
            "pred_prob": pred_prob,
            "pred_state": pred_state,
            "forecast_last": forecast_last,
            "anomaly_flags": anomaly_flags,
            "anomaly_scores": anomaly_scores,
        }

    def get_dataset_series(
        self,
        day: Optional[int] = None,
        event_id: Optional[int] = None,
        max_points: int = 360,
    ) -> Dict[str, Any]:
        df = self._get_dataset_df()
        if len(df) == 0:
            return {"available": False, "points": [], "appliances": []}

        interval_s = 60.0
        if len(df) > 1:
            interval_s = float(np.median(np.diff(df["timestamp_ms"].to_numpy())) / 1000.0)

        events_path = DATASET_DIR / "nilm_events.csv"
        selected_event = None
        if event_id is not None and events_path.exists():
            ev_df = pd.read_csv(events_path)
            if 0 <= int(event_id) < len(ev_df):
                ev = ev_df.iloc[int(event_id)]
                selected_event = ev.to_dict()
                selected_event["event_id"] = int(event_id)
                t0 = pd.to_datetime(ev["timestamp_iso"], utc=True) - pd.Timedelta(minutes=90)
                t1 = pd.to_datetime(ev["end_iso"], utc=True) + pd.Timedelta(minutes=90)
                ts_all = pd.to_datetime(df["timestamp_iso"], utc=True)
                mask = (ts_all >= t0) & (ts_all <= t1)
                idx_matches = np.flatnonzero(mask.to_numpy())
                if len(idx_matches) > 0:
                    start_i = int(idx_matches[0])
                    end_i = int(idx_matches[-1]) + 1
                else:
                    start_i, end_i = 0, min(len(df), 360)
            else:
                start_i, end_i = 0, min(len(df), 360)
        else:
            day_num = max(1, min(30, int(day or 25)))
            base_ms = int(df["timestamp_ms"].iloc[0])
            day_start_ms = base_ms + (day_num - 1) * 86_400_000
            day_end_ms = day_start_ms + 86_400_000
            ts_arr = df["timestamp_ms"].to_numpy()
            idx_matches = np.flatnonzero((ts_arr >= day_start_ms) & (ts_arr < day_end_ms))
            if len(idx_matches) > 0:
                start_i = int(idx_matches[0])
                end_i = int(idx_matches[-1]) + 1
            else:
                samples_per_day = int(round(86400.0 / interval_s))
                start_i = max(0, len(df) - samples_per_day)
                end_i = len(df)

        # Include causal warmup context before start_i so rolling features are exact
        warmup = max(70, int(round(3600.0 / interval_s)) + 5)
        ctx_start = max(0, start_i - warmup)
        df_ctx = df.iloc[ctx_start:end_i].reset_index(drop=True)
        X_ctx = build_refined_features(df_ctx, interval_s=interval_s, allow_partial_warmup=True)

        offset = start_i - ctx_start
        df_slice = df_ctx.iloc[offset:].reset_index(drop=True)
        X_slice = X_ctx.iloc[offset:].reset_index(drop=True)

        preds = self.predict_features(X_slice)
        slugs = preds.get("slugs", [])

        # Compute appliance energy summary over this exact slice (before downsampling)
        slice_hours = interval_s / 3600.0
        app_breakdown = []
        for s in slugs:
            true_col = f"{s}_kw"
            true_vals = df_slice[true_col].to_numpy() if true_col in df_slice.columns else np.zeros(len(df_slice))
            pred_vals = preds["pred_kw"].get(s, np.zeros(len(df_slice)))
            app_breakdown.append(
                {
                    "appliance": s,
                    "actual_kwh": round(float(true_vals.sum() * slice_hours), 3),
                    "predicted_kwh": round(float(pred_vals.sum() * slice_hours), 3),
                    "actual_peak_kw": round(float(true_vals.max()), 3),
                    "predicted_peak_kw": round(float(pred_vals.max()), 3),
                    "mae_kw": round(float(np.mean(np.abs(true_vals - pred_vals))), 4),
                    "last_pred_kw": round(float(pred_vals[-1]), 3) if len(pred_vals) else 0.0,
                    "last_state": int(preds["pred_state"][s][-1]) if s in preds["pred_state"] and len(preds["pred_state"][s]) else 0,
                }
            )
        app_breakdown.sort(key=lambda x: x["predicted_kwh"], reverse=True)

        # Downsample if slice exceeds max_points
        n_rows = len(df_slice)
        step = max(1, int(np.ceil(n_rows / max(10, int(max_points)))))
        indices = list(range(0, n_rows, step))

        top_slugs = [a["appliance"] for a in app_breakdown[:6]]
        points = []
        for i in indices:
            row = df_slice.iloc[i]
            pt: Dict[str, Any] = {
                "timestamp_ms": int(row["timestamp_ms"]),
                "timestamp_iso": str(row["timestamp_iso"]),
                "aggregate_kw": round(float(row["aggregate_kw"]), 3),
                "aggregate_pf": round(float(row["aggregate_pf"]), 3),
                "aggregate_voltage_v": round(float(row["aggregate_voltage_v"]), 2),
                "aggregate_hz": round(float(row["aggregate_hz"]), 2),
                "predicted_total_kw": round(
                    float(sum(preds["pred_kw"][s][i] for s in slugs)), 3
                ) if slugs else 0.0,
                "anomaly": bool(preds["anomaly_flags"][i]) if i < len(preds["anomaly_flags"]) else False,
                "actual_appliances": {},
                "predicted_appliances": {},
            }
            for s in top_slugs:
                if f"{s}_kw" in row:
                    pt["actual_appliances"][s] = round(float(row[f"{s}_kw"]), 3)
                if s in preds["pred_kw"]:
                    pt["predicted_appliances"][s] = round(float(preds["pred_kw"][s][i]), 3)
            points.append(pt)

        return {
            "available": True,
            "rows_in_window": int(n_rows),
            "downsample_step": int(step),
            "selected_event": selected_event,
            "top_appliances": top_slugs,
            "appliance_breakdown": app_breakdown,
            "forecast_end": preds["forecast_last"],
            "anomaly_count": int(sum(1 for f in preds["anomaly_flags"] if f)),
            "points": points,
        }

    def predict_live_load(
        self,
        em2m: Dict[str, Any],
        em4m: Dict[str, Any],
        kw_history: Optional[List[float]] = None,
    ) -> Dict[str, Any]:
        """Classify live connected single-phase / bench load using the PlugLoad bundle."""
        em4_kw = float(em4m.get("kw", 0.0) or 0.0)
        em2_kw = float(em2m.get("kw", 0.0) or 0.0)
        active_kw = max(0.0, em4_kw + em2_kw)
        active_w = active_kw * 1000.0

        v1 = float(em4m.get("v1", 0.0) or 0.0)
        v2 = float(em4m.get("v2", 0.0) or 0.0)
        v3 = float(em4m.get("v3", 0.0) or 0.0)
        v_eff = v1 if v1 > 10.0 else float(em2m.get("v", 0.0) or 0.0)
        i_eff = float(em4m.get("i1", 0.0) or 0.0) + float(em2m.get("i", 0.0) or 0.0)
        kva_va = (float(em4m.get("kva", 0.0) or 0.0) + float(em2m.get("kva", 0.0) or 0.0)) * 1000.0
        kvar_var = abs(float(em4m.get("kvar", 0.0) or 0.0) + float(em2m.get("kvar", 0.0) or 0.0)) * 1000.0
        pf = float(em4m.get("pf", 0.0) or 0.0) or float(em2m.get("pf", 1.0) or 1.0)
        is_single_phase = (v2 < 15.0 and v3 < 15.0 and v_eff > 50.0)

        if active_w < 5.0:
            return {
                "detected_device": "Standby (No Load)",
                "confidence": 1.0,
                "active_w": round(active_w, 1),
                "is_single_phase": is_single_phase,
                "is_laptop": False,
                "model_ready": self._plugload_bundle is not None,
            }

        bundle = self._plugload_bundle
        if bundle is None:
            return {
                "detected_device": "Active Load" if active_w >= 5.0 else "Standby",
                "confidence": 0.0,
                "active_w": round(active_w, 1),
                "is_single_phase": is_single_phase,
                "is_laptop": False,
                "model_ready": False,
            }

        hist_w = [max(0.0, float(x) * 1000.0) for x in (kw_history or []) if x is not None]
        if not hist_w:
            hist_w = [active_w]
        p5 = float(np.mean(hist_w[-2:]))
        p10 = float(np.mean(hist_w[-4:]))
        p30 = float(np.mean(hist_w[-10:]))

        X_row = np.array(
            [[v_eff, i_eff, active_w, max(kva_va, active_w), kvar_var, pf, p5, p10, p30]],
            dtype=np.float32,
        )
        probs = bundle["model"].predict_proba(X_row)[0]
        classes = bundle["classes"]
        best_i = int(np.argmax(probs))
        label = str(classes[best_i])
        conf = float(probs[best_i])
        return {
            "detected_device": label,
            "confidence": round(conf, 3),
            "active_w": round(active_w, 1),
            "is_single_phase": is_single_phase,
            "is_laptop": "laptop" in label.lower(),
            "model_ready": True,
        }

    def get_model_status(self) -> Dict[str, Any]:
        """Return real bundle availability and metadata without claiming undocumented versions."""
        bundle_specs = (
            ("nilm", "nilm_refined_bundle.joblib", self._nilm_bundle),
            ("forecast", "forecast_refined_bundle.joblib", self._forecast_bundle),
            ("anomaly", "anomaly_refined_bundle.joblib", self._anomaly_bundle),
            ("plugload", "plugload_classifier_bundle.joblib", self._plugload_bundle),
        )
        models = []
        for name, filename, bundle in bundle_specs:
            path = MODELS_DIR / filename
            features = list(bundle.get("feature_names", [])) if isinstance(bundle, dict) else []
            slugs = list(bundle.get("slugs", [])) if isinstance(bundle, dict) else []
            classes = list(bundle.get("classes", [])) if isinstance(bundle, dict) else []
            models.append(
                {
                    "name": name,
                    "filename": filename,
                    "loaded": bundle is not None,
                    "version": "bundle-v1",
                    "last_file_update": (
                        pd.Timestamp(path.stat().st_mtime, unit="s", tz="UTC").isoformat()
                        if path.exists()
                        else None
                    ),
                    "features": features,
                    "supported_outputs": slugs or classes,
                    "horizons_min": list(bundle.get("horizons_min", [])) if isinstance(bundle, dict) else [],
                }
            )

        report_path = MODELS_DIR / "refined_report.json"
        report = json.loads(report_path.read_text()) if report_path.exists() else {}
        manifest_path = DATASET_DIR / "nilm_manifest.json"
        manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
        return {
            "models": models,
            "models_ready": self.models_ready,
            "dataset": manifest,
            "evaluation": report,
            "live_inference": "available",
        }

    def predict_live_bundle(
        self,
        timestamps_ms: List[int],
        aggregate_kw: List[float],
        aggregate_kvar: List[float],
        aggregate_kva: List[float],
        aggregate_pf: List[float],
        aggregate_voltage_v: List[float],
        aggregate_hz: List[float],
        em2m: Dict[str, Any],
        em4m: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Run live refined bundles on a causal rolling aggregate history."""
        n = min(
            len(timestamps_ms),
            len(aggregate_kw),
            len(aggregate_kvar),
            len(aggregate_kva),
            len(aggregate_pf),
            len(aggregate_voltage_v),
            len(aggregate_hz),
        )
        if n < 2:
            return {
                "available": False,
                "reason": "Insufficient live history",
                "appliances": [],
                "forecast": [],
                "anomaly": None,
            }

        ts_ms = np.asarray(timestamps_ms[-n:], dtype=np.int64)
        agg_df = pd.DataFrame(
            {
                "timestamp_ms": ts_ms,
                "timestamp_iso": pd.to_datetime(ts_ms, unit="ms", utc=True).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                "aggregate_kw": np.asarray(aggregate_kw[-n:], dtype=float),
                "aggregate_kvar": np.asarray(aggregate_kvar[-n:], dtype=float),
                "aggregate_kva": np.asarray(aggregate_kva[-n:], dtype=float),
                "aggregate_pf": np.asarray(aggregate_pf[-n:], dtype=float),
                "aggregate_voltage_v": np.asarray(aggregate_voltage_v[-n:], dtype=float),
                "aggregate_hz": np.asarray(aggregate_hz[-n:], dtype=float),
            }
        )
        if len(agg_df) > 1:
            interval_s = max(1.0, float(np.median(np.diff(agg_df["timestamp_ms"].to_numpy())) / 1000.0))
        else:
            interval_s = 60.0

        X = build_refined_features(agg_df, interval_s=interval_s, allow_partial_warmup=True)
        preds = self.predict_features(X)

        appliances = []
        for slug in preds.get("slugs", []):
            kw_values = preds["pred_kw"].get(slug)
            state_values = preds["pred_state"].get(slug)
            prob_values = preds["pred_prob"].get(slug)
            if kw_values is None or len(kw_values) == 0:
                continue
            appliances.append(
                {
                    "appliance": slug,
                    "power_w": round(float(kw_values[-1]) * 1000.0, 1),
                    "state": int(state_values[-1]) if state_values is not None and len(state_values) else 0,
                    "probability": round(float(prob_values[-1]), 3) if prob_values is not None and len(prob_values) else 0.0,
                }
            )
        appliances.sort(key=lambda item: item["power_w"], reverse=True)

        anomaly = None
        if preds.get("anomaly_flags"):
            anomaly = {
                "status": "abnormal" if bool(preds["anomaly_flags"][-1]) else "normal",
                "score": float(preds["anomaly_scores"][-1]) if preds.get("anomaly_scores") else 0.0,
                "timestamp_ms": int(ts_ms[-1]),
                "measurement_kw": round(float(aggregate_kw[-1]), 3),
            }

        plugload = self.predict_live_load(em2m, em4m, aggregate_kw)
        return {
            "available": True,
            "interval_s": round(interval_s, 2),
            "appliances": appliances,
            "forecast": preds.get("forecast_last", []),
            "anomaly": anomaly,
            "plugload": plugload,
        }

    def predict_on_db_readings(self, rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Convert DB rows to the unified aggregate_* schema and run refined predictions."""
        if not rows:
            return {"count": 0, "appliances": [], "forecast": [], "anomaly_count": 0, "series": []}

        raw_df = pd.DataFrame(rows).sort_values("timestamp_ms", kind="mergesort").reset_index(drop=True)

        # Resample to 60s when DB span is >= 5 minutes; otherwise preserve native interval
        ts_vals = [int(r["timestamp_ms"]) for r in rows if r.get("timestamp_ms") is not None]
        span_s = (max(ts_vals) - min(ts_vals)) / 1000.0 if len(ts_vals) > 1 else 0.0
        resample_s = 60.0 if span_s >= 300.0 else None

        agg_df = dataframe_from_db_readings(rows, resample_interval_s=resample_s)
        if len(agg_df) == 0:
            return {"count": 0, "appliances": [], "forecast": [], "anomaly_count": 0, "series": []}

        interval_s = 60.0
        if len(agg_df) > 1:
            med_ms = float(np.median(np.diff(agg_df["timestamp_ms"].to_numpy())))
            interval_s = max(1.0, med_ms / 1000.0)

        X = build_refined_features(agg_df, interval_s=interval_s, allow_partial_warmup=True)
        preds = self.predict_features(X)
        slugs = preds.get("slugs", [])

        v2_vals = pd.to_numeric(raw_df.get("em4m_v2", 0.0), errors="coerce").fillna(0.0)
        v3_vals = pd.to_numeric(raw_df.get("em4m_v3", 0.0), errors="coerce").fillna(0.0)
        kw_raw = (
            pd.to_numeric(raw_df.get("em4m_kw", 0.0), errors="coerce").fillna(0.0)
            + pd.to_numeric(raw_df.get("em2m_kw", 0.0), errors="coerce").fillna(0.0)
        ).clip(lower=0.0)
        is_single_phase_bench = bool((v2_vals < 15.0).mean() >= 0.8 and (v3_vals < 15.0).mean() >= 0.8 and kw_raw.max() < 2.0)

        appliances = []
        detected_device = "Standby (No Load)"
        if is_single_phase_bench and self._plugload_bundle is not None:
            bundle = self._plugload_bundle
            v1_raw = pd.to_numeric(raw_df.get("em4m_v1", 0.0), errors="coerce").fillna(0.0)
            v2m_raw = pd.to_numeric(raw_df.get("em2m_v", 0.0), errors="coerce").fillna(0.0)
            v_eff = v1_raw.where(v1_raw > 10.0, v2m_raw)
            i_eff = (
                pd.to_numeric(raw_df.get("em4m_i1", 0.0), errors="coerce").fillna(0.0)
                + pd.to_numeric(raw_df.get("em2m_i", 0.0), errors="coerce").fillna(0.0)
            )
            kva_raw = (
                pd.to_numeric(raw_df.get("em4m_kva", 0.0), errors="coerce").fillna(0.0)
                + pd.to_numeric(raw_df.get("em2m_kva", 0.0), errors="coerce").fillna(0.0)
            ).clip(lower=kw_raw)
            kvar_raw = (
                pd.to_numeric(raw_df.get("em4m_kvar", 0.0), errors="coerce").fillna(0.0)
                + pd.to_numeric(raw_df.get("em2m_kvar", 0.0), errors="coerce").fillna(0.0)
            ).abs()
            pf_raw = pd.to_numeric(raw_df.get("em4m_pf", 1.0), errors="coerce").fillna(1.0)
            w_raw = kw_raw * 1000.0

            X_pl = pd.DataFrame(
                {
                    "voltage_v": v_eff,
                    "current_a": i_eff,
                    "active_power_w": w_raw,
                    "apparent_power_va": kva_raw * 1000.0,
                    "reactive_power_var": kvar_raw * 1000.0,
                    "power_factor": pf_raw,
                    "p_roll_mean_5s": w_raw.rolling(2, min_periods=1).mean(),
                    "p_roll_mean_10s": w_raw.rolling(4, min_periods=1).mean(),
                    "p_roll_mean_30s": w_raw.rolling(10, min_periods=1).mean(),
                }
            ).to_numpy(dtype=np.float32)

            on_mask = (w_raw >= 10.0).to_numpy()
            ts_ms_arr = pd.to_numeric(raw_df["timestamp_ms"], errors="coerce").fillna(0).to_numpy(dtype="int64")
            dt_s = np.diff(ts_ms_arr, prepend=ts_ms_arr[0]) / 1000.0
            dt_s = np.clip(dt_s, 0.0, 30.0)
            if len(dt_s) > 1:
                dt_s[0] = float(np.median(dt_s[1:]))
            dt_hours = dt_s / 3600.0

            probs_all = bundle["model"].predict_proba(X_pl)
            classes = bundle["classes"]
            pred_idx = np.argmax(probs_all, axis=1)

            latest_on = bool(on_mask[-1])
            if latest_on:
                detected_device = str(classes[int(pred_idx[-1])])
            elif on_mask.any():
                last_on_i = int(np.flatnonzero(on_mask)[-1])
                detected_device = f"Standby (Last: {classes[int(pred_idx[last_on_i])]})"

            for c_idx, cls_name in enumerate(classes):
                cls_mask = on_mask & (pred_idx == c_idx)
                if not cls_mask.any():
                    continue
                cls_kw = np.where(cls_mask, kw_raw.to_numpy(), 0.0)
                active_vals = kw_raw.to_numpy()[cls_mask]
                est_kwh = float(np.sum(cls_kw * dt_hours))
                appliances.append(
                    {
                        "appliance": cls_name,
                        "estimated_kwh": round(est_kwh, 4),
                        "mean_kw": round(float(active_vals.mean()), 4),
                        "peak_kw": round(float(active_vals.max()), 4),
                        "on_share_pct": round(float(cls_mask.mean() * 100.0), 1),
                        "latest_kw": round(float(cls_kw[-1]), 4),
                        "latest_prob": round(float(probs_all[-1, c_idx]) if latest_on else 0.0, 3),
                        "latest_state": int(latest_on and pred_idx[-1] == c_idx),
                    }
                )
            appliances.sort(key=lambda x: x["estimated_kwh"], reverse=True)

        if not appliances:
            hours_per_step = interval_s / 3600.0
            for s in slugs:
                p_kw = preds["pred_kw"].get(s, np.zeros(len(agg_df)))
                p_prob = preds["pred_prob"].get(s, np.zeros(len(agg_df)))
                p_st = preds["pred_state"].get(s, np.zeros(len(agg_df), dtype=int))
                appliances.append(
                    {
                        "appliance": s,
                        "estimated_kwh": round(float(p_kw.sum() * hours_per_step), 4),
                        "mean_kw": round(float(p_kw.mean()), 4),
                        "peak_kw": round(float(p_kw.max()), 4),
                        "on_share_pct": round(float(p_st.mean() * 100.0), 1),
                        "latest_kw": round(float(p_kw[-1]), 4),
                        "latest_prob": round(float(p_prob[-1]), 3),
                        "latest_state": int(p_st[-1]),
                    }
                )
            appliances.sort(key=lambda x: x["estimated_kwh"], reverse=True)

        latest_agg = agg_df.iloc[-1]
        forecast_out = preds["forecast_last"]
        if is_single_phase_bench and forecast_out:
            # Anchor bench forecast bounds to observed single-device power scale
            recent_kw = float(latest_agg["aggregate_kw"])
            recent_std = float(agg_df["aggregate_kw"].tail(15).std() or 0.01)
            for fc_pt in forecast_out:
                blended = 0.85 * recent_kw + 0.15 * min(float(fc_pt["predicted_kw"]), recent_kw + 0.05)
                band = max(0.01, min(0.15, recent_std * 1.5))
                fc_pt["predicted_kw"] = round(max(0.0, blended), 3)
                fc_pt["lower_bound"] = round(max(0.0, blended - band), 3)
                fc_pt["upper_bound"] = round(blended + band, 3)

        return {
            "source": "voltix_energy.db",
            "raw_rows_analyzed": len(rows),
            "resampled_points": len(agg_df),
            "interval_s": round(interval_s, 2),
            "is_single_phase_bench": is_single_phase_bench,
            "detected_device": detected_device,
            "latest_aggregate": {
                "timestamp_ms": int(latest_agg["timestamp_ms"]),
                "timestamp_iso": str(latest_agg["timestamp_iso"]),
                "aggregate_kw": float(latest_agg["aggregate_kw"]),
                "aggregate_kvar": float(latest_agg["aggregate_kvar"]),
                "aggregate_kva": float(latest_agg["aggregate_kva"]),
                "aggregate_pf": float(latest_agg["aggregate_pf"]),
                "aggregate_voltage_v": float(latest_agg["aggregate_voltage_v"]),
                "aggregate_hz": float(latest_agg["aggregate_hz"]),
            },
            "appliances": appliances,
            "forecast": forecast_out,
            "anomaly_count": int(sum(1 for f in preds["anomaly_flags"] if f)),
            "latest_anomaly": bool(preds["anomaly_flags"][-1]) if preds["anomaly_flags"] else False,
            "latest_anomaly_score": float(preds["anomaly_scores"][-1]) if preds["anomaly_scores"] else 0.0,
        }


nilm_service = NilmDatasetService()
