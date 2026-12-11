import time
import math
import numpy as np
from collections import deque
from datetime import datetime

try:
    from sklearn.ensemble import IsolationForest
except ImportError:
    IsolationForest = None

import os
import json
import pandas as pd

from nilm_features import build_refined_features

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config.json")

class PredictiveAnalyticsEngine:
    def __init__(self, history_len=300):
        self.history_len = history_len
        # Buffers for time-series forecasting & ML
        self.timestamps = deque(maxlen=history_len)
        self.em4m_kw_history = deque(maxlen=history_len)
        self.em2m_kw_history = deque(maxlen=history_len)
        self.total_kw_history = deque(maxlen=history_len)
        self.kvar_history = deque(maxlen=history_len)
        self.kva_history = deque(maxlen=history_len)
        self.v_line_history = deque(maxlen=history_len)
        self.hz_history = deque(maxlen=history_len)
        self.v_history = deque(maxlen=history_len)
        self.i_history = deque(maxlen=history_len)
        self.pf_history = deque(maxlen=history_len)
        
        # Default Comprehensive Configuration Dictionary
        self.config = {
            "serial_port": "/dev/ttyS0",
            "baud_rate": 115200,
            "nominal_voltage": 230.0,
            "contract_demand_kw": 25.0,
            "baseline_healthy_kw": 10.2,
            "baseline_healthy_current": 14.8,
            "baseline_healthy_pf": 0.96,
            "mechanical_wear_pct": 15.0,
            "pf_warning_threshold": 0.85,
            "overload_warn_pct": 88.0,
            "sag_threshold_pct": 10.0,
            "swell_threshold_pct": 10.0,
            "pvur_limit": 2.5,
            "pcur_limit": 15.0,
            "frequency_nominal": 50.0,
            "frequency_tolerance": 0.50,
            "tariff_rate_kwh": 7.50,
            "carbon_factor": 0.82
        }

        # Load persisted threshold configurations from disk if present
        self._load_config()

        # Cumulative trackers
        self.start_time = time.time()
        self.last_update_time = time.time()
        self.total_kwh_accumulated = 0.0

        # NILM / Isolation Forest Model
        self.ml_model = None
        self._init_baseline_ml_model()

    def _load_config(self):
        try:
            if os.path.exists(CONFIG_PATH):
                with open(CONFIG_PATH, "r") as f:
                    data = json.load(f)
                    for k, v in data.items():
                        if k in self.config:
                            if isinstance(self.config[k], int):
                                self.config[k] = int(v)
                            elif isinstance(self.config[k], float):
                                self.config[k] = float(v)
                            else:
                                self.config[k] = str(v)
        except Exception as e:
            print(f"[Analytics] Config load error: {e}")

    def _save_config(self):
        try:
            with open(CONFIG_PATH, "w") as f:
                json.dump(self.config, f, indent=2)
        except Exception as e:
            print(f"[Analytics] Config save error: {e}")

    # Property helpers for convenient access
    @property
    def nominal_voltage(self): return self.config["nominal_voltage"]
    @property
    def contract_demand_kw(self): return self.config["contract_demand_kw"]
    @property
    def baseline_healthy_kw(self): return self.config["baseline_healthy_kw"]
    @property
    def baseline_healthy_current(self): return self.config["baseline_healthy_current"]
    @property
    def baseline_healthy_pf(self): return self.config["baseline_healthy_pf"]
    @property
    def pf_warning_threshold(self): return self.config["pf_warning_threshold"]
    @property
    def mechanical_wear_pct(self): return self.config["mechanical_wear_pct"]
    @property
    def overload_warn_pct(self): return self.config["overload_warn_pct"]
    @property
    def sag_threshold_pct(self): return self.config["sag_threshold_pct"]
    @property
    def swell_threshold_pct(self): return self.config["swell_threshold_pct"]
    @property
    def pvur_limit(self): return self.config["pvur_limit"]
    @property
    def pcur_limit(self): return self.config["pcur_limit"]
    @property
    def frequency_nominal(self): return self.config["frequency_nominal"]
    @property
    def frequency_tolerance(self): return self.config["frequency_tolerance"]
    @property
    def tariff_rate_kwh(self): return self.config["tariff_rate_kwh"]
    @property
    def carbon_factor(self): return self.config["carbon_factor"]
    @property
    def serial_port(self): return self.config["serial_port"]
    @property
    def baud_rate(self): return self.config["baud_rate"]

    def _init_baseline_ml_model(self):
        """
        Train Isolation Forest on calibrated healthy baseline electrical signatures (NILM)
        Features: [Active kW, Current avg, PF, Apparent kVA]
        """
        if IsolationForest is None:
            return

        np.random.seed(42)
        base_kw = np.random.normal(self.baseline_healthy_kw, 0.4, 250)
        base_i = np.random.normal(self.baseline_healthy_current, 0.5, 250)
        base_pf = np.random.normal(self.baseline_healthy_pf, 0.015, 250)
        base_kva = base_kw / np.clip(base_pf, 0.5, 1.0)

        X_train = np.column_stack([base_kw, base_i, base_pf, base_kva])
        self.ml_model = IsolationForest(n_estimators=50, contamination=0.05, random_state=42)
        self.ml_model.fit(X_train)

    def get_config(self):
        return dict(self.config)

    def set_config(self, **kwargs):
        retrain_needed = False
        for k, v in kwargs.items():
            if v is not None and k in self.config:
                if isinstance(self.config[k], int):
                    self.config[k] = int(v)
                elif isinstance(self.config[k], float):
                    self.config[k] = float(v)
                else:
                    self.config[k] = str(v)
                if k in ("baseline_healthy_kw", "baseline_healthy_current", "baseline_healthy_pf"):
                    retrain_needed = True

        if retrain_needed:
            self._init_baseline_ml_model()

        self._save_config()
        return self.get_config()

    def reset_to_defaults(self):
        defaults = {
            "serial_port": "/dev/ttyS0",
            "baud_rate": 115200,
            "nominal_voltage": 230.0,
            "contract_demand_kw": 25.0,
            "baseline_healthy_kw": 10.2,
            "baseline_healthy_current": 14.8,
            "baseline_healthy_pf": 0.96,
            "mechanical_wear_pct": 15.0,
            "pf_warning_threshold": 0.85,
            "overload_warn_pct": 88.0,
            "sag_threshold_pct": 10.0,
            "swell_threshold_pct": 10.0,
            "pvur_limit": 2.5,
            "pcur_limit": 15.0,
            "frequency_nominal": 50.0,
            "frequency_tolerance": 0.50,
            "tariff_rate_kwh": 7.50,
            "carbon_factor": 0.82
        }
        self.config.update(defaults)
        self._init_baseline_ml_model()
        self._save_config()
        return self.get_config()

    def calibrate_baseline(self, em4m):
        """
        Auto-calibrate healthy baseline parameters directly from current live telemetry.
        """
        kw = float(em4m.get('kw', 0.0))
        pf = float(em4m.get('pf', 1.0))
        i1 = float(em4m.get('i1', 0.0))
        i2 = float(em4m.get('i2', 0.0))
        i3 = float(em4m.get('i3', 0.0))
        i_avg = (i1 + i2 + i3) / 3.0 if (i1 + i2 + i3) > 0 else 0.0

        if kw > 0.1:
            self.config["baseline_healthy_kw"] = round(kw, 2)
            self.config["baseline_healthy_pf"] = round(max(0.5, min(1.0, pf)), 2)
            if i_avg > 0:
                self.config["baseline_healthy_current"] = round(i_avg, 2)
            self._init_baseline_ml_model()
            self._save_config()
            return {
                "status": "success",
                "baseline_healthy_kw": self.config["baseline_healthy_kw"],
                "baseline_healthy_pf": self.config["baseline_healthy_pf"],
                "baseline_healthy_current": self.config["baseline_healthy_current"]
            }
        return {"status": "error", "message": "No active machine load detected on RS485 (<0.1 kW) to calibrate baseline"}

    def push_data(self, em2m, em4m):
        """
        em2m: dict with v, i, pf, hz, kw, kvar, kva, kwh, kvarh, kvah
        em4m: dict with v1, v2, v3, i1, i2, i3, pf, hz, kw, kvar, kva, kwh, kvarh
        """
        now = time.time()
        dt = (now - self.last_update_time) / 3600.0 # hours
        self.last_update_time = now
        
        total_kw = float(em4m.get('kw', 0.0)) + float(em2m.get('kw', 0.0))
        if dt > 0 and dt < 0.1:
            self.total_kwh_accumulated += total_kw * dt

        total_kvar = float(em4m.get('kvar', 0.0)) + float(em2m.get('kvar', 0.0))
        total_kva = float(em4m.get('kva', 0.0)) + float(em2m.get('kva', 0.0))
        v_line = float(em4m.get('v1', 0.0)) or float(em2m.get('v', 0.0))
        hz_val = float(em4m.get('hz', 0.0)) or float(em2m.get('hz', 50.0))
        pf_val = float(em4m.get('pf', 0.0)) or float(em2m.get('pf', 1.0))

        self.timestamps.append(now)
        self.em4m_kw_history.append(float(em4m.get('kw', 0.0)))
        self.em2m_kw_history.append(float(em2m.get('kw', 0.0)))
        self.total_kw_history.append(total_kw)
        self.kvar_history.append(total_kvar)
        self.kva_history.append(total_kva)
        self.v_line_history.append(v_line)
        self.hz_history.append(hz_val)
        self.v_history.append([float(em4m.get('v1', 0.0)), float(em4m.get('v2', 0.0)), float(em4m.get('v3', 0.0))])
        self.i_history.append([float(em4m.get('i1', 0.0)), float(em4m.get('i2', 0.0)), float(em4m.get('i3', 0.0))])
        self.pf_history.append(pf_val)

    def seed_from_db_rows(self, rows):
        """Seed rolling buffers from persisted SQLite telemetry rows on startup."""
        if not rows:
            return
        for r in rows[-self.history_len:]:
            ts = float(r.get("timestamp_ms", time.time() * 1000)) / 1000.0
            em4_kw = float(r.get("em4m_kw", 0.0))
            em2_kw = float(r.get("em2m_kw", 0.0))
            tot_kw = float(r.get("total_kw", em4_kw + em2_kw))
            kvar = float(r.get("em4m_kvar", 0.0)) + float(r.get("em2m_kvar", 0.0))
            kva = float(r.get("em4m_kva", 0.0)) + float(r.get("em2m_kva", 0.0))
            v1 = float(r.get("em4m_v1", 0.0))
            v2 = float(r.get("em4m_v2", 0.0))
            v3 = float(r.get("em4m_v3", 0.0))
            v_line = v1 if v1 > 10.0 else float(r.get("em2m_v", 0.0))
            hz = float(r.get("em4m_hz", 0.0)) or float(r.get("em2m_hz", 50.0))
            pf = float(r.get("em4m_pf", 0.0)) or float(r.get("em2m_pf", 1.0))

            self.timestamps.append(ts)
            self.em4m_kw_history.append(em4_kw)
            self.em2m_kw_history.append(em2_kw)
            self.total_kw_history.append(tot_kw)
            self.kvar_history.append(kvar)
            self.kva_history.append(kva)
            self.v_line_history.append(v_line)
            self.hz_history.append(hz)
            self.v_history.append([v1, v2, v3])
            self.i_history.append([float(r.get("em4m_i1", 0.0)), float(r.get("em4m_i2", 0.0)), float(r.get("em4m_i3", 0.0))])
            self.pf_history.append(pf)

    def evaluate_machine_faults(self, em4m, em2m=None):
        """
        Diagnose the 3 specific industrial machine faults specified by engineering:
        1. Mechanical Wear (Bearings / Friction): Monitor Current & Active Power.
           If machine requires steadily increasing power above baseline for the same load -> flags friction / bearing degradation.
        2. Stator / Winding Health: Monitor Power Factor.
           Dropping PF under load signals insulation breakdown or winding faults.
        3. Overloading: Maximum Demand (Active & Apparent Power).
           Spikes trigger alerts to prevent thermal burnout.
        """
        if em2m is None:
            em2m = {}
        em2m_v = float(em2m.get('v', 0.0))
        kw = float(em4m.get('kw', 0.0))
        kva = float(em4m.get('kva', 0.0))
        pf = float(em4m.get('pf', 1.0))
        v1 = float(em4m.get('v1', 0.0))
        i1 = float(em4m.get('i1', 0.0))
        i2 = float(em4m.get('i2', 0.0))
        i3 = float(em4m.get('i3', 0.0))
        i_avg = (i1 + i2 + i3) / 3.0 if (i1 + i2 + i3) > 0 else 0.0

        # 1. Mechanical Wear (Bearings & Friction) Indicator
        excess_power_ratio = float((kw - self.baseline_healthy_kw) / self.baseline_healthy_kw if self.baseline_healthy_kw > 0 else 0.0)
        wear_limit_ratio = self.mechanical_wear_pct / 100.0
        bearing_wear_detected = bool(excess_power_ratio > wear_limit_ratio and pf > (self.pf_warning_threshold + 0.02) and kw < self.contract_demand_kw * (self.overload_warn_pct / 100.0))
        bearing_score = float(max(20.0, 100.0 - (excess_power_ratio * 150.0))) if bearing_wear_detected else 98.0

        # 2. Stator / Motor Winding Health Indicator
        winding_fault_detected = bool(pf < self.pf_warning_threshold and kw > 2.0)
        winding_health_score = float(max(15.0, (pf / max(0.01, self.baseline_healthy_pf)) * 100.0)) if winding_fault_detected else 99.0

        # 3. Overload & Thermal Burnout Risk
        overload_detected = bool(kw >= (self.contract_demand_kw * (self.overload_warn_pct / 100.0)))
        thermal_stress_score = float((kw / self.contract_demand_kw) * 100.0 if self.contract_demand_kw > 0 else 0.0)

        # 4. Machine Learning NILM Isolation Forest Anomaly Detection
        ml_anomaly = False
        ml_score = 95.0 # Health probability
        total_active_kw = kw + float(em2m.get('kw', 0.0))
        if self.ml_model and total_active_kw > 0.01:
            try:
                features = np.array([[kw, i_avg, pf, kva]])
                pred = self.ml_model.predict(features)[0] # -1 = anomaly, 1 = normal
                raw_score = float(self.ml_model.decision_function(features)[0]) # negative = anomaly
                ml_anomaly = bool(pred == -1 and kw > 0.5)
                ml_score = float(round(max(5.0, min(100.0, (raw_score + 0.3) * 160.0)), 1))
            except Exception:
                ml_anomaly = False

        # Determine High-Level Status & Action Items
        v2 = float(em4m.get('v2', 0.0))
        v3 = float(em4m.get('v3', 0.0))
        is_single_phase = (v2 < 15.0 and v3 < 15.0 and (v1 > 50.0 or em2m_v > 50.0))
        v_live = v1 if v1 > 50.0 else em2m_v
        hz_live = float(em4m.get('hz', 0.0)) or float(em2m.get('hz', 50.0))

        if total_active_kw < 0.005 and (v1 > 50.0 or em2m_v > 50.0):
            machine_status = "GRID READY"
            status_class = "optimal"
            headline = f"Grid Voltage Live ({v_live:.1f}V): Bench Monitor Standby"
            action_message = f"Single-phase supply active at {v_live:.1f}V ({hz_live:.2f} Hz). Connect device (e.g. Dell G15 Laptop) to monitor live load."
        elif kw == 0.0 and v1 == 0.0:
            machine_status = "STANDBY"
            status_class = "neutral"
            headline = "System Idle / Awaiting Hardware Data"
            action_message = f"Listening on {self.config.get('serial_port', '/dev/ttyS0')} @ {self.config.get('baud_rate', 115200)} baud."
        elif overload_detected:
            machine_status = "OVERLOAD ALERT"
            status_class = "danger"
            headline = "Thermal Overload: Demand Exceeds Safety Limit"
            action_message = "Reduce equipment load immediately to prevent thermal damage."
        elif winding_fault_detected:
            machine_status = "STATOR WARNING"
            status_class = "danger"
            headline = "Stator Insulation Degradation (Low PF)"
            action_message = "Power factor dropped under load. Inspect stator insulation."
        elif bearing_wear_detected:
            machine_status = "MECHANICAL WEAR"
            status_class = "warning"
            headline = f"Excess Power Draw (+{int(excess_power_ratio*100)}%): Friction Detected"
            action_message = "Higher power draw indicates mechanical friction or bearing wear."
        elif ml_anomaly:
            machine_status = "SIGNATURE DRIFT"
            status_class = "warning"
            headline = "Electrical Signature Diverged from Baseline"
            action_message = "Abnormal harmonic pattern detected. Schedule preventive inspection."
        elif is_single_phase and total_active_kw < 1.0:
            machine_status = "ACTIVE LOAD"
            status_class = "optimal"
            headline = f"Single-Phase Load Active ({total_active_kw * 1000:.0f} W)"
            action_message = f"Supply {v_live:.1f}V · {hz_live:.2f} Hz · PF {pf:.2f}. All electrical parameters healthy."
        else:
            machine_status = "NORMAL"
            status_class = "optimal"
            headline = "Machine Operating Within Normal Baseline"
            action_message = "All electrical signatures, temperatures, and power parameters are healthy."

        return {
            "machine_status": str(machine_status),
            "status_class": str(status_class),
            "headline": str(headline),
            "action_message": str(action_message),
            "bearing_wear_detected": bool(bearing_wear_detected),
            "bearing_health_score": round(float(bearing_score), 1),
            "winding_fault_detected": bool(winding_fault_detected),
            "winding_health_score": round(float(winding_health_score), 1),
            "overload_detected": bool(overload_detected),
            "thermal_stress_pct": round(min(100.0, float(thermal_stress_score)), 1),
            "ml_anomaly_detected": bool(ml_anomaly),
            "ml_model_score": float(ml_score)
        }

    def _build_live_agg_df(self):
        if len(self.timestamps) < 2:
            return None
        ts_ms = [int(t * 1000) for t in self.timestamps]
        return pd.DataFrame({
            "timestamp_ms": ts_ms,
            "timestamp_iso": pd.to_datetime(ts_ms, unit="ms", utc=True).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "aggregate_kw": list(self.total_kw_history),
            "aggregate_kvar": list(self.kvar_history),
            "aggregate_kva": list(self.kva_history),
            "aggregate_pf": list(self.pf_history),
            "aggregate_voltage_v": list(self.v_line_history),
            "aggregate_hz": list(self.hz_history),
        })

    def forecast_load(self, horizon_steps=15, step_seconds=60):
        """
        Refined load forecaster combining Damped Holt's Exponential Smoothing
        with the dataset-trained HistGradientBoosting multi-horizon forecaster.
        """
        series = list(self.total_kw_history) if self.total_kw_history else list(self.em4m_kw_history)
        now = time.time()
        future_timestamps = [int((now + (i + 1) * step_seconds) * 1000) for i in range(horizon_steps)]

        if len(series) < 6:
            current_kw = float(series[-1]) if series else 0.0
            return {
                "timestamps": future_timestamps,
                "predicted_kw": [round(current_kw, 3)] * horizon_steps,
                "upper_bound": [round(current_kw * 1.08 + 0.15, 3)] * horizon_steps,
                "lower_bound": [round(max(0.0, current_kw * 0.92 - 0.15), 3)] * horizon_steps,
                "trend": "Stable",
                "peak_projected_kw": round(current_kw, 3),
                "peak_risk": "Low",
                "model_used": "Baseline Persistence (Warming Up)",
            }

        y = np.array(series, dtype=float)
        # 1. Damped Holt's linear trend smoothing (non-exploding, smooth)
        alpha, beta, phi = 0.35, 0.15, 0.82
        level = float(y[0])
        trend_s = float(y[1] - y[0]) if len(y) > 1 else 0.0
        one_step_errs = []
        for val in y[1:]:
            pred_one = level + phi * trend_s
            one_step_errs.append(abs(val - pred_one))
            prev_level = level
            level = alpha * float(val) + (1.0 - alpha) * pred_one
            trend_s = beta * (level - prev_level) + (1.0 - beta) * phi * trend_s

        ewma_preds = []
        phi_sum = 0.0
        for h in range(1, horizon_steps + 1):
            phi_sum += phi ** h
            ewma_preds.append(max(0.0, level + phi_sum * trend_s))
        future_y = np.array(ewma_preds, dtype=float)
        model_used = "Damped EWMA"

        # 2. Blend with dataset-trained HistGradientBoosting multi-horizon forecaster for whole-site/machine loads
        try:
            from nilm_service import nilm_service
            if nilm_service._forecast_bundle is not None and float(y[-1]) >= 0.30:
                agg_df = self._build_live_agg_df()
                if agg_df is not None and len(agg_df) >= 6:
                    ts_arr = np.array(list(self.timestamps), dtype=float)
                    dt_med = float(np.median(np.diff(ts_arr))) if len(ts_arr) > 1 else float(step_seconds)
                    interval_s = max(1.0, dt_med)
                    X_live = build_refined_features(agg_df, interval_s=interval_s, allow_partial_warmup=True)
                    preds = nilm_service.predict_features(X_live)
                    fc_pts = preds.get("forecast_last") or []
                    if fc_pts:
                        fc_h = np.array([p["horizon_min"] for p in fc_pts], dtype=float)
                        fc_y = np.array([p["predicted_kw"] for p in fc_pts], dtype=float)
                        target_h = np.arange(1, horizon_steps + 1, dtype=float) * (step_seconds / 60.0)
                        ml_curve = np.interp(target_h, fc_h, fc_y)
                        ml_weight = 0.65
                        future_y = np.clip((1.0 - ml_weight) * future_y + ml_weight * ml_curve, 0.0, None)
                        model_used = "Refined HGBR + Damped EWMA"
        except Exception:
            pass

        mad = float(np.median(one_step_errs)) if one_step_errs else float(np.std(y))
        sigma = max(0.02, 1.4826 * mad)
        expansion = np.sqrt(np.arange(1, horizon_steps + 1, dtype=float)) * sigma * 1.35
        upper = future_y + expansion
        lower = np.clip(future_y - expansion, 0.0, None)

        delta = float(future_y[-1] - y[-1])
        thresh = max(0.05, float(y[-1]) * 0.08)
        if delta > thresh:
            trend = "Rising"
        elif delta < -thresh:
            trend = "Declining"
        else:
            trend = "Stable"

        peak_proj = float(np.max(upper))
        peak_risk = "High" if peak_proj > self.contract_demand_kw else ("Moderate" if peak_proj > self.contract_demand_kw * 0.85 else "Low")

        return {
            "timestamps": future_timestamps,
            "predicted_kw": [round(float(v), 3) for v in future_y],
            "upper_bound": [round(float(v), 3) for v in upper],
            "lower_bound": [round(float(v), 3) for v in lower],
            "trend": trend,
            "peak_projected_kw": round(peak_proj, 3),
            "peak_risk": peak_risk,
            "model_used": model_used,
        }

    def detect_anomalies(self, em2m, em4m):
        """
        Evaluate Power Quality standards: Voltage Sag/Swell, PVUR, PCUR, PF penalty
        """
        alerts_active = []
        
        v1 = float(em4m.get('v1', 0.0))
        v2 = float(em4m.get('v2', 0.0))
        v3 = float(em4m.get('v3', 0.0))
        i1 = float(em4m.get('i1', 0.0))
        i2 = float(em4m.get('i2', 0.0))
        i3 = float(em4m.get('i3', 0.0))
        pf = float(em4m.get('pf', 1.0))
        hz = float(em4m.get('hz', 50.0))
        kw = float(em4m.get('kw', 0.0))
        
        voltages = [v for v in [v1, v2, v3] if v > 0]
        currents = [i1, i2, i3]

        # Check single-phase bench test mode (L2 & L3 physically unwired)
        em2m_v = float(em2m.get('v', 0.0)) if em2m else 0.0
        is_single_phase = (v2 < 15.0 and v3 < 15.0 and (v1 > 50.0 or em2m_v > 50.0))

        low_v_thresh = self.nominal_voltage * (1.0 - (self.sag_threshold_pct / 100.0))
        high_v_thresh = self.nominal_voltage * (1.0 + (self.swell_threshold_pct / 100.0))
        critical_sag_thresh = self.nominal_voltage * 0.80

        for idx, v in enumerate([v1, v2, v3], start=1):
            if is_single_phase and idx in (2, 3):
                # Suppress false sag alarms for intentionally unwired phases on single-phase bench
                continue
            if v > 0:
                if v < critical_sag_thresh:
                    alerts_active.append({
                        "level": "critical",
                        "type": "Severe Voltage Sag",
                        "message": f"Phase V{idx} at {v:.1f}V (< 80% nominal). Risk to sensitive motor & control equipment."
                    })
                elif v < low_v_thresh:
                    alerts_active.append({
                        "level": "warning",
                        "type": "Voltage Sag",
                        "message": f"Phase V{idx} dropped to {v:.1f}V (< {100 - self.sag_threshold_pct:.0f}% of {self.nominal_voltage}V)."
                    })
                elif v > high_v_thresh:
                    alerts_active.append({
                        "level": "warning",
                        "type": "Voltage Swell",
                        "message": f"Phase V{idx} surged to {v:.1f}V (> {100 + self.swell_threshold_pct:.0f}% of {self.nominal_voltage}V)."
                    })

        pvur = 0.0
        pcur = 0.0
        if not is_single_phase:
            if len(voltages) == 3:
                v_avg = sum(voltages) / 3.0
                if v_avg > 0:
                    max_v_dev = max(abs(v - v_avg) for v in voltages)
                    pvur = (max_v_dev / v_avg) * 100.0

            i_avg = sum(currents) / 3.0
            if i_avg > 1.0:
                max_i_dev = max(abs(i - i_avg) for i in currents)
                pcur = (max_i_dev / i_avg) * 100.0

            if pvur > self.pvur_limit:
                alerts_active.append({
                    "level": "critical",
                    "type": "High Voltage Unbalance",
                    "message": f"Phase voltage unbalance is {pvur:.1f}% (> {self.pvur_limit}% limit). Motor derating required!"
                })
            elif pvur > (self.pvur_limit * 0.5):
                alerts_active.append({
                    "level": "warning",
                    "type": "Voltage Asymmetry",
                    "message": f"Phase voltage unbalance at {pvur:.1f}%."
                })

            if pcur > self.pcur_limit and i_avg > 3.0:
                alerts_active.append({
                    "level": "warning",
                    "type": "Current Unbalance",
                    "message": f"Phase current unbalance is {pcur:.1f}% (> {self.pcur_limit}% limit). Check single-phase load distribution."
                })

        if pf < 0.75 and kw > 1.0:
            alerts_active.append({
                "level": "critical",
                "type": "Severe Low Power Factor",
                "message": f"System PF is {pf:.2f}. Reactive surcharge penalty applicable!"
            })
        elif pf < self.pf_warning_threshold and kw > 0.5:
            alerts_active.append({
                "level": "warning",
                "type": "Low Power Factor",
                "message": f"PF is {pf:.2f} (< {self.pf_warning_threshold} threshold). Inefficient reactive draw."
            })

        if hz > 10.0 and abs(hz - self.frequency_nominal) > self.frequency_tolerance:
            alerts_active.append({
                "level": "warning",
                "type": "Frequency Deviation",
                "message": f"Frequency at {hz:.2f} Hz (Nominal {self.frequency_nominal} ± {self.frequency_tolerance} Hz)."
            })

        if kw > self.contract_demand_kw:
            alerts_active.append({
                "level": "critical",
                "type": "Contract Demand Violation",
                "message": f"Active power {kw:.1f} kW exceeds contract limit ({self.contract_demand_kw:.1f} kW)!"
            })

        return {
            "alerts": alerts_active,
            "pvur": round(pvur, 2),
            "pcur": round(pcur, 2),
            "is_single_phase": is_single_phase,
            "has_critical": any(a["level"] == "critical" for a in alerts_active),
            "has_warning": any(a["level"] == "warning" for a in alerts_active)
        }

    def compute_health_index(self, em4m, anomaly_data, machine_diagnostics):
        """
        Calculates Asset Health & Predictive Maintenance Score (0-100%)
        """
        score = 100.0
        
        is_single_phase = anomaly_data.get('is_single_phase', False)
        pvur = anomaly_data.get('pvur', 0.0)
        pcur = anomaly_data.get('pcur', 0.0)
        pf = float(em4m.get('pf', 1.0))
        if pf <= 0.0:
            pf = 1.0
        kw = float(em4m.get('kw', 0.0))

        if not is_single_phase:
            if pvur > 1.0:
                score -= min(25.0, (pvur - 1.0) * 10.0)
            if pcur > 5.0:
                score -= min(25.0, (pcur - 5.0) * 1.5)
        if pf < 0.95:
            score -= min(25.0, (0.95 - pf) * 60.0)

        load_ratio = kw / max(1.0, self.contract_demand_kw)
        if load_ratio > 0.85:
            score -= min(25.0, (load_ratio - 0.85) * 80.0)

        # Incorporate machine mechanical wear penalties
        if machine_diagnostics.get('bearing_wear_detected'):
            score -= 20.0
        if machine_diagnostics.get('winding_fault_detected'):
            score -= 30.0

        score = max(5.0, min(100.0, score))
        
        if score >= 90:
            status = "Optimal Condition"
            recommendation = machine_diagnostics.get('action_message')
            badge_class = "optimal"
        elif score >= 75:
            status = "Good / Minor Drift"
            recommendation = machine_diagnostics.get('action_message')
            badge_class = "good"
        elif score >= 50:
            status = "Degrading / Wear Detected"
            recommendation = machine_diagnostics.get('action_message')
            badge_class = "warning"
        else:
            status = "Critical Maintenance Required"
            recommendation = machine_diagnostics.get('action_message')
            badge_class = "danger"

        rul_impact = "Normal Aging" if score >= 85 else ("Accelerated Thermal Wear (1.5x)" if score >= 65 else "Severe Stress Degradation (3.4x)")

        return {
            "score": round(score, 1),
            "status": status,
            "recommendation": recommendation,
            "badge_class": badge_class,
            "rul_impact": rul_impact
        }

    def compute_cost_and_carbon(self, em2m, em4m):
        total_kw = float(em4m.get('kw', 0.0)) + float(em2m.get('kw', 0.0))
        hourly_cost = total_kw * self.tariff_rate_kwh
        daily_projected = hourly_cost * 24.0
        monthly_projected = daily_projected * 30.0

        accumulated_kwh = self.total_kwh_accumulated + (float(em4m.get('kwh', 0.0)) or float(em2m.get('kwh', 0.0)))
        accumulated_cost = accumulated_kwh * self.tariff_rate_kwh
        carbon_emitted_kg = accumulated_kwh * self.carbon_factor

        return {
            "hourly_cost": round(hourly_cost, 2),
            "daily_projected": round(daily_projected, 2),
            "monthly_projected": round(monthly_projected, 2),
            "accumulated_cost": round(accumulated_cost, 2),
            "carbon_emitted_kg": round(carbon_emitted_kg, 2),
            "tariff_rate": self.tariff_rate_kwh,
            "carbon_factor": self.carbon_factor
        }

    def get_full_analytics(self, em2m, em4m):
        machine_diagnostics = self.evaluate_machine_faults(em4m, em2m)
        anomalies = self.detect_anomalies(em2m, em4m)
        forecast = self.forecast_load(horizon_steps=15, step_seconds=60)
        health = self.compute_health_index(em4m, anomalies, machine_diagnostics)
        cost_carbon = self.compute_cost_and_carbon(em2m, em4m)

        nilm_live = None
        refined_live = None
        try:
            from nilm_service import nilm_service
            nilm_live = nilm_service.predict_live_load(em2m, em4m, list(self.total_kw_history))
            refined_live = nilm_service.predict_live_bundle(
                [int(t * 1000) for t in self.timestamps],
                list(self.total_kw_history),
                list(self.kvar_history),
                list(self.kva_history),
                list(self.pf_history),
                list(self.v_line_history),
                list(self.hz_history),
                em2m,
                em4m,
            )
            if nilm_live and nilm_live.get("active_w", 0.0) >= 5.0 and anomalies.get("is_single_phase"):
                dev = nilm_live["detected_device"]
                conf = int(round(nilm_live["confidence"] * 100))
                machine_diagnostics["detected_device"] = dev
                if machine_diagnostics["machine_status"] in ("ACTIVE LOAD", "NORMAL"):
                    machine_diagnostics["headline"] = f"Connected Load: {dev} ({nilm_live['active_w']:.0f} W)"
                    if conf > 0:
                        machine_diagnostics["action_message"] = f"NILM identified {dev} ({conf}% confidence) · Single-phase parameters healthy."
        except Exception as exc:
            refined_live = {
                "available": False,
                "reason": "Live model inference failed",
                "error": str(exc),
            }
            nilm_live = {
                "model_ready": False,
                "detected_device": "Unavailable",
                "confidence": 0.0,
                "error": str(exc),
            }

        return {
            "timestamp": int(time.time() * 1000),
            "forecast": forecast,
            "anomalies": anomalies,
            "health": health,
            "machine_diagnostics": machine_diagnostics,
            "cost_carbon": cost_carbon,
            "nilm_live": nilm_live,
            "refined_live": refined_live,
        }
