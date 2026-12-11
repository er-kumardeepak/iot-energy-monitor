"""Build unified 30-day NILM dataset and train refined HGBR, Forecast, Anomaly, and PlugLoad models
from the real VOLTEX_NILM iAWE + PlugLoad datasets and Voltix SQLite telemetry.
"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import (
    HistGradientBoostingClassifier,
    HistGradientBoostingRegressor,
    IsolationForest,
    RandomForestClassifier,
    RandomForestRegressor,
)
from sklearn.metrics import f1_score, mean_absolute_error, mean_squared_error, precision_score, recall_score
from sklearn.preprocessing import StandardScaler

from nilm_features import build_refined_features

PROJECT_ROOT = Path(__file__).resolve().parent
VOLTEX_ROOT = PROJECT_ROOT / "VOLTEX_NILM" / "VOLTEX_NILM"
DATASET_DIR = PROJECT_ROOT / "dataset"
MODELS_DIR = PROJECT_ROOT / "models"
DB_PATH = PROJECT_ROOT / "data" / "voltix_energy.db"

APPLIANCE_COLS = [
    "fridge_w",
    "air_conditioner_w",
    "air_conditioner_m5_w",
    "laptop_computer_w",
    "water_filter_w",
    "television_w",
    "washing_machine_w",
    "kitchen_outlets_w",
    "iron_w",
]

ON_THRESHOLD_KW = 0.010  # 10 W
WINDOW_START = pd.Timestamp("2013-06-28 00:00:00+00:00")
WINDOW_END = WINDOW_START + pd.Timedelta(days=30)


def _load_mains_electrical_1min(start_s: int, end_s: int) -> pd.DataFrame:
    """Load real VAR, VA, f, VLN, PF from iAWE mains meters 1.csv and 2.csv at 1-min resolution."""
    iawe_dir = VOLTEX_ROOT / "dataset" / "aggregate_fan" / "iawe"
    frames = []
    for meter_id in (1, 2):
        path = iawe_dir / f"{meter_id}.csv"
        df = pd.read_csv(path, low_memory=False)
        df.columns = [c.strip() for c in df.columns]
        ts = pd.to_numeric(df["timestamp"], errors="coerce")
        mask = (ts >= start_s) & (ts < end_s)
        sub = df.loc[mask].copy()
        sub["timestamp"] = pd.to_numeric(sub["timestamp"], errors="coerce").astype("int64")
        for col in ("W", "VAR", "VA", "f", "VLN", "PF"):
            sub[col] = pd.to_numeric(sub[col], errors="coerce")
        sub["minute_s"] = (sub["timestamp"] // 60) * 60
        grp = sub.groupby("minute_s", as_index=True)[["W", "VAR", "VA", "f", "VLN", "PF"]].mean()
        grp.columns = [f"{col}_{meter_id}" for col in grp.columns]
        frames.append(grp)

    joined = frames[0].join(frames[1], how="outer").sort_index()
    # Clean invalid sensor spikes
    v1 = joined["VLN_1"].where((joined["VLN_1"] > 150) & (joined["VLN_1"] < 280))
    v2 = joined["VLN_2"].where((joined["VLN_2"] > 150) & (joined["VLN_2"] < 280))
    f1 = joined["f_1"].where((joined["f_1"] > 45) & (joined["f_1"] < 55))
    f2 = joined["f_2"].where((joined["f_2"] > 45) & (joined["f_2"] < 55))

    out = pd.DataFrame(index=joined.index)
    out["mains_var"] = joined["VAR_1"].fillna(0.0) + joined["VAR_2"].fillna(0.0)
    out["mains_va"] = joined["VA_1"].fillna(0.0) + joined["VA_2"].fillna(0.0)
    out["mains_vln"] = pd.concat([v1, v2], axis=1).mean(axis=1)
    out["mains_hz"] = pd.concat([f1, f2], axis=1).mean(axis=1)
    return out


def build_dataset() -> pd.DataFrame:
    print("[1/5] Preparing 30-day unified NILM dataset from real iAWE archives...")
    DATASET_DIR.mkdir(parents=True, exist_ok=True)
    MODELS_DIR.mkdir(parents=True, exist_ok=True)

    nilm_10s_path = VOLTEX_ROOT / "dataset" / "processed" / "nilm_10s.csv.gz"
    df_10s = pd.read_csv(nilm_10s_path)

    start_s = int(WINDOW_START.timestamp())
    end_s = int(WINDOW_END.timestamp())
    sub = df_10s[(df_10s["block_start_s"] >= start_s) & (df_10s["block_start_s"] < end_s)].copy()
    sub["minute_s"] = (sub["block_start_s"] // 60) * 60

    keep_cols = ["mains_w"] + APPLIANCE_COLS
    agg_1m = sub.groupby("minute_s", as_index=True)[keep_cols].mean().sort_index()

    elec_1m = _load_mains_electrical_1min(start_s, end_s)
    merged = agg_1m.join(elec_1m, how="left")

    # Fill rare single-minute electrical channel blanks with median/nearby values
    merged["mains_vln"] = merged["mains_vln"].ffill().bfill().fillna(230.0)
    merged["mains_hz"] = merged["mains_hz"].ffill().bfill().fillna(50.0)
    merged["mains_var"] = merged["mains_var"].ffill().bfill().fillna(0.0)
    merged["mains_va"] = merged["mains_va"].ffill().bfill()
    merged["mains_va"] = np.maximum(merged["mains_va"].fillna(merged["mains_w"]), merged["mains_w"])

    agg_kw = (merged["mains_w"] / 1000.0).clip(lower=0.0)
    agg_kvar = merged["mains_var"] / 1000.0
    agg_kva = (merged["mains_va"] / 1000.0).clip(lower=agg_kw)
    agg_pf = np.where(agg_kva > 1e-4, np.clip(agg_kw / agg_kva, 0.0, 1.0), 1.0)

    ts_ms = (merged.index.to_numpy(dtype="int64") * 1000)
    dt_utc = pd.to_datetime(ts_ms, unit="ms", utc=True)

    out = pd.DataFrame(
        {
            "timestamp_ms": ts_ms,
            "timestamp_iso": dt_utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "aggregate_kw": np.round(agg_kw.to_numpy(), 4),
            "aggregate_kvar": np.round(agg_kvar.to_numpy(), 4),
            "aggregate_kva": np.round(agg_kva.to_numpy(), 4),
            "aggregate_pf": np.round(agg_pf, 4),
            "aggregate_voltage_v": np.round(merged["mains_vln"].to_numpy(), 2),
            "aggregate_hz": np.round(merged["mains_hz"].to_numpy(), 2),
        }
    )

    summary_rows = []
    slugs: List[str] = []
    for col in APPLIANCE_COLS:
        slug = col[:-2]  # strip _w
        slugs.append(slug)
        kw_vals = np.clip(merged[col].fillna(0.0).to_numpy(dtype=float) / 1000.0, 0.0, None)
        st_vals = (kw_vals >= ON_THRESHOLD_KW).astype(int)
        out[f"{slug}_kw"] = np.round(kw_vals, 4)
        out[f"{slug}_state"] = st_vals
        summary_rows.append(
            {
                "appliance": slug,
                "total_kwh": round(float(kw_vals.sum() / 60.0), 3),
                "mean_kw": round(float(kw_vals.mean()), 4),
                "peak_kw": round(float(kw_vals.max()), 4),
                "on_share_pct": round(float(st_vals.mean() * 100.0), 2),
                "measured_samples": int(merged[col].notna().sum()),
            }
        )

    out = out.sort_values("timestamp_ms", kind="mergesort").reset_index(drop=True)
    out.to_csv(DATASET_DIR / "nilm_full.csv", index=False)

    summary_df = pd.DataFrame(summary_rows).sort_values("total_kwh", ascending=False)
    summary_df.to_csv(DATASET_DIR / "nilm_appliance_summary.csv", index=False)

    events = _extract_real_events(out)
    pd.DataFrame(events).to_csv(DATASET_DIR / "nilm_events.csv", index=False)

    manifest = {
        "source": "iAWE (Zenodo 24361973, CC BY 4.0) + PlugLoad (VOLTEX_NILM)",
        "window_start_iso": str(out["timestamp_iso"].iloc[0]),
        "window_end_iso": str(out["timestamp_iso"].iloc[-1]),
        "sampling_interval_s": 60.0,
        "duration_days": 30.0,
        "rows": int(len(out)),
        "appliances": slugs,
        "events_count": len(events),
    }
    (DATASET_DIR / "nilm_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"    Saved dataset/nilm_full.csv ({len(out):,} rows, {len(slugs)} appliances, {len(events)} events)")
    return out


def _extract_real_events(df: pd.DataFrame) -> List[Dict[str, Any]]:
    """Identify real operational events (voltage sags, peak demand, laptop & heavy appliance sessions)."""
    events: List[Dict[str, Any]] = []
    ts_iso = df["timestamp_iso"].tolist()

    def add_contiguous(mask: np.ndarray, ev_type: str, detail_fn, min_len: int = 3, max_events: int = 4):
        idx = np.flatnonzero(mask)
        if len(idx) == 0:
            return
        groups = np.split(idx, np.where(np.diff(idx) > 3)[0] + 1)
        groups = [g for g in groups if len(g) >= min_len]
        # Sort by intensity / length
        groups.sort(key=lambda g: len(g), reverse=True)
        for g in groups[:max_events]:
            s_i, e_i = int(g[0]), int(g[-1])
            events.append(
                {
                    "timestamp_iso": ts_iso[s_i],
                    "end_iso": ts_iso[e_i],
                    "duration_min": int(e_i - s_i + 1),
                    "type": ev_type,
                    "detail": detail_fn(df.iloc[s_i : e_i + 1]),
                }
            )

    # 1. Voltage sag events (< 207 V)
    add_contiguous(
        (df["aggregate_voltage_v"] < 207.0).to_numpy(),
        "Voltage Sag",
        lambda sl: f"Min {sl['aggregate_voltage_v'].min():.1f} V",
        min_len=2,
        max_events=3,
    )
    # 2. High aggregate demand peaks (> 3.5 kW)
    add_contiguous(
        (df["aggregate_kw"] >= 3.5).to_numpy(),
        "Peak Load Surge",
        lambda sl: f"Peak {sl['aggregate_kw'].max():.2f} kW (Mean {sl['aggregate_kw'].mean():.2f} kW)",
        min_len=10,
        max_events=4,
    )
    # 3. Laptop active sessions (laptop_computer_kw >= 0.025 kW)
    add_contiguous(
        (df["laptop_computer_kw"] >= 0.025).to_numpy(),
        "Laptop Session",
        lambda sl: f"Laptop avg {sl['laptop_computer_kw'].mean()*1000:.0f} W (Peak {sl['laptop_computer_kw'].max()*1000:.0f} W)",
        min_len=20,
        max_events=4,
    )
    # 4. Washing machine / Iron cycles
    add_contiguous(
        (df["washing_machine_kw"] >= 0.05).to_numpy(),
        "Washing Machine Cycle",
        lambda sl: f"Peak {sl['washing_machine_kw'].max():.2f} kW",
        min_len=5,
        max_events=3,
    )
    add_contiguous(
        (df["iron_kw"] >= 0.20).to_numpy(),
        "Iron Heating Burst",
        lambda sl: f"Peak {sl['iron_kw'].max():.2f} kW",
        min_len=2,
        max_events=2,
    )

    events.sort(key=lambda e: e["timestamp_iso"])
    return events


def _eval_nilm_predictions(df_test: pd.DataFrame, slugs: List[str], pred_kw: Dict[str, np.ndarray], pred_state: Dict[str, np.ndarray]) -> Dict[str, Any]:
    per_app = []
    tot_true = np.zeros(len(df_test), dtype=float)
    tot_pred = np.zeros(len(df_test), dtype=float)

    for s in slugs:
        y_true = df_test[f"{s}_kw"].to_numpy(dtype=float)
        y_st = df_test[f"{s}_state"].to_numpy(dtype=int)
        p_kw = pred_kw[s]
        p_st = pred_state[s]
        tot_true += y_true
        tot_pred += p_kw

        mae = float(mean_absolute_error(y_true, p_kw))
        f1 = float(f1_score(y_st, p_st, zero_division=0))
        prec = float(precision_score(y_st, p_st, zero_division=0))
        rec = float(recall_score(y_st, p_st, zero_division=0))
        per_app.append(
            {
                "appliance": s,
                "mae_kw": round(mae, 4),
                "state_f1": round(f1, 4),
                "state_precision": round(prec, 4),
                "state_recall": round(rec, 4),
                "on_share_test_pct": round(float(y_st.mean() * 100.0), 2),
            }
        )

    denom_nde = float(np.sum(tot_true ** 2))
    nde = float(np.sum((tot_true - tot_pred) ** 2) / denom_nde) if denom_nde > 1e-9 else 0.0
    true_kwh = float(tot_true.sum() / 60.0)
    pred_kwh = float(tot_pred.sum() / 60.0)
    energy_err = float((pred_kwh - true_kwh) / true_kwh * 100.0) if true_kwh > 1e-9 else 0.0

    return {
        "test_metrics": {
            "macro_mae_kw": round(float(np.mean([a["mae_kw"] for a in per_app])), 4),
            "macro_state_f1": round(float(np.mean([a["state_f1"] for a in per_app])), 4),
            "aggregate_nde": round(nde, 4),
            "total_energy_error_pct": round(energy_err, 2),
        },
        "per_appliance": per_app,
    }


def train_nilm_models(df: pd.DataFrame) -> None:
    print("[2/5] Building causal features and training Baseline RandomForest vs Refined Two-Stage HGBR...")
    t0 = time.time()
    X_df = build_refined_features(df, interval_s=60.0, allow_partial_warmup=False)
    valid_mask = X_df.notna().all(axis=1).to_numpy()
    df_clean = df.loc[valid_mask].reset_index(drop=True)
    X_clean = X_df.loc[valid_mask].reset_index(drop=True)

    feature_names = list(X_clean.columns)
    X_all = X_clean.to_numpy(dtype=np.float32)

    n = len(df_clean)
    split_idx = int(n * 0.70)
    val_idx = int(split_idx * 0.80)  # chronological train (56%), val (14%), test (30%)

    X_tr, X_va, X_te = X_all[:val_idx], X_all[val_idx:split_idx], X_all[split_idx:]
    X_trva = X_all[:split_idx]
    df_te = df_clean.iloc[split_idx:].reset_index(drop=True)

    slugs = [c[:-3] for c in df.columns if c.endswith("_kw") and not c.startswith("aggregate")]

    # --- Baseline RandomForest ---
    base_pred_kw: Dict[str, np.ndarray] = {}
    base_pred_st: Dict[str, np.ndarray] = {}
    for s in slugs:
        y_trva = df_clean[f"{s}_kw"].iloc[:split_idx].to_numpy(dtype=float)
        st_trva = df_clean[f"{s}_state"].iloc[:split_idx].to_numpy(dtype=int)

        rf_reg = RandomForestRegressor(n_estimators=20, max_depth=10, max_samples=0.4, min_samples_leaf=5, n_jobs=-1, random_state=42)
        rf_reg.fit(X_trva, y_trva)
        p_kw = np.clip(rf_reg.predict(X_te), 0.0, None)

        if len(np.unique(st_trva)) > 1:
            rf_clf = RandomForestClassifier(n_estimators=20, max_depth=10, max_samples=0.4, min_samples_leaf=5, n_jobs=-1, random_state=42)
            rf_clf.fit(X_trva, st_trva)
            p_st = rf_clf.predict(X_te).astype(int)
        else:
            const_s = int(st_trva[0])
            p_st = np.full(len(X_te), const_s, dtype=int)

        base_pred_kw[s] = p_kw
        base_pred_st[s] = p_st
        print(f"    [RF] {s} done", flush=True)

    baseline_report = _eval_nilm_predictions(df_te, slugs, base_pred_kw, base_pred_st)
    (DATASET_DIR / "baseline_report.json").write_text(json.dumps(baseline_report, indent=2), encoding="utf-8")
    print(f"    Baseline RF: macro_mae={baseline_report['test_metrics']['macro_mae_kw']} kW, macro_f1={baseline_report['test_metrics']['macro_state_f1']}")

    # --- Refined Two-Stage HGBR ---
    regressors: Dict[str, Any] = {}
    classifiers: Dict[str, Any] = {}
    thresholds: Dict[str, float] = {}
    gate_modes: Dict[str, str] = {}
    max_caps: Dict[str, float] = {}
    always_const: Dict[str, int] = {}

    ref_pred_kw: Dict[str, np.ndarray] = {}
    ref_pred_st: Dict[str, np.ndarray] = {}
    ref_per_app_extra: Dict[str, Dict[str, Any]] = {}

    for s in slugs:
        y_all = df_clean[f"{s}_kw"].to_numpy(dtype=float)
        st_all = df_clean[f"{s}_state"].to_numpy(dtype=int)

        y_tr, y_va = y_all[:val_idx], y_all[val_idx:split_idx]
        st_tr, st_va = st_all[:val_idx], st_all[val_idx:split_idx]
        y_trva, st_trva = y_all[:split_idx], st_all[:split_idx]

        cap = float(max(0.05, np.max(y_trva) * 1.15))
        max_caps[s] = round(cap, 4)

        # Stage 1: Classifier + Validation threshold selection
        if len(np.unique(st_tr)) > 1 and len(np.unique(st_va)) > 1:
            clf_val = HistGradientBoostingClassifier(max_iter=80, max_depth=6, learning_rate=0.07, random_state=42)
            clf_val.fit(X_tr, st_tr)
            va_probs = clf_val.predict_proba(X_va)[:, 1]
            best_tau, best_f1 = 0.5, -1.0
            for tau in np.linspace(0.20, 0.80, 25):
                f1_v = f1_score(st_va, (va_probs >= tau).astype(int), zero_division=0)
                if f1_v > best_f1:
                    best_f1 = f1_v
                    best_tau = float(tau)
        else:
            best_tau = 0.5
            va_probs = np.full(len(X_va), float(st_trva[0]), dtype=float)

        # Stage 2: Regressor + Validation gate mode selection
        reg_val = HistGradientBoostingRegressor(max_iter=80, max_depth=6, learning_rate=0.07, random_state=42)
        reg_val.fit(X_tr, y_tr)
        va_raw = np.clip(reg_val.predict(X_va), 0.0, cap)
        va_st_pred = (va_probs >= best_tau).astype(int)

        candidates = {
            "unconditional": va_raw,
            "hard_gate": va_raw * va_st_pred,
            "soft_gate": va_raw * np.where(va_probs >= best_tau, 1.0, va_probs),
        }
        best_mode = min(candidates.keys(), key=lambda m: mean_absolute_error(y_va, candidates[m]))

        # Fit final models on full train+val block (first 70%)
        reg_final = HistGradientBoostingRegressor(max_iter=100, max_depth=6, learning_rate=0.07, random_state=42)
        reg_final.fit(X_trva, y_trva)
        regressors[s] = reg_final

        if len(np.unique(st_trva)) > 1:
            clf_final = HistGradientBoostingClassifier(max_iter=100, max_depth=6, learning_rate=0.07, random_state=42)
            clf_final.fit(X_trva, st_trva)
            classifiers[s] = clf_final
            te_probs = clf_final.predict_proba(X_te)[:, 1]
        else:
            classifiers[s] = None
            always_const[s] = int(st_trva[0])
            te_probs = np.full(len(X_te), float(st_trva[0]), dtype=float)

        print(f"    [HGBR] {s} done (tau={best_tau:.2f}, gate={best_mode})", flush=True)

        thresholds[s] = round(best_tau, 3)
        gate_modes[s] = best_mode

        te_raw = np.clip(reg_final.predict(X_te), 0.0, cap)
        te_st = (te_probs >= best_tau).astype(int)
        if best_mode == "hard_gate":
            te_kw = te_raw * te_st
        elif best_mode == "soft_gate":
            te_kw = te_raw * np.where(te_probs >= best_tau, 1.0, te_probs)
        else:
            te_kw = te_raw

        ref_pred_kw[s] = te_kw
        ref_pred_st[s] = te_st
        ref_per_app_extra[s] = {"threshold": thresholds[s], "gate_mode": best_mode}

    nilm_bundle = {
        "slugs": slugs,
        "feature_names": feature_names,
        "regressors": regressors,
        "classifiers": classifiers,
        "thresholds": thresholds,
        "gate_modes": gate_modes,
        "max_caps": max_caps,
        "always_const": always_const,
    }
    joblib.dump(nilm_bundle, MODELS_DIR / "nilm_refined_bundle.joblib", compress=3)

    refined_eval = _eval_nilm_predictions(df_te, slugs, ref_pred_kw, ref_pred_st)
    for row in refined_eval["per_appliance"]:
        row.update(ref_per_app_extra[row["appliance"]])

    # --- Refined Load Forecaster (+1, +3, +5, +10, +15 min) ---
    print("[3/5] Training Refined Multi-Horizon HGBR Load Forecaster...")
    horizons = [1, 3, 5, 10, 15]
    y_agg = df_clean["aggregate_kw"].to_numpy(dtype=float)
    fc_models = {}
    q05_res = {}
    q95_res = {}
    fc_comparison = []

    for h in horizons:
        # Target at t + h
        y_target = pd.Series(y_agg).shift(-h).to_numpy()
        valid_h = np.isfinite(y_target)
        # Split strictly aligned with split_idx
        tr_end = min(split_idx, len(y_target) - h)
        X_fc_tr = X_all[:tr_end]
        y_fc_tr = y_target[:tr_end]

        te_mask = np.arange(len(y_target)) >= split_idx
        te_mask &= valid_h
        X_fc_te = X_all[te_mask]
        y_fc_te = y_target[te_mask]
        y_cur_te = y_agg[te_mask]

        m = HistGradientBoostingRegressor(max_iter=100, max_depth=6, learning_rate=0.06, random_state=42)
        m.fit(X_fc_tr, y_fc_tr)
        pred_te = np.clip(m.predict(X_fc_te), 0.0, None)
        res = y_fc_te - pred_te

        # Legacy polyfit (degree-2 over last 12 samples) vs Persistence
        pers_mae = float(mean_absolute_error(y_fc_te, y_cur_te))
        poly_preds = []
        te_indices = np.flatnonzero(te_mask)
        t_x = np.arange(12, dtype=float)
        for idx_i in te_indices:
            win_y = y_agg[max(0, idx_i - 11) : idx_i + 1]
            if len(win_y) >= 4:
                coef = np.polyfit(np.arange(len(win_y), dtype=float), win_y, deg=min(2, len(win_y) - 1))
                p_val = float(np.clip(np.polyval(coef, len(win_y) - 1 + h), 0.0, max(y_agg) * 1.5))
            else:
                p_val = float(y_agg[idx_i])
            poly_preds.append(p_val)
        poly_mae = float(mean_absolute_error(y_fc_te, poly_preds))

        fc_models[h] = m
        q05_res[h] = round(float(np.percentile(res, 5)), 4)
        q95_res[h] = round(float(np.percentile(res, 95)), 4)

        fc_comparison.append(
            {
                "horizon_min": h,
                "refined_mae_kw": round(float(mean_absolute_error(y_fc_te, pred_te)), 4),
                "persistence_mae_kw": round(pers_mae, 4),
                "legacy_polyfit_mae_kw": round(poly_mae, 4),
                "refined_rmse_kw": round(float(np.sqrt(mean_squared_error(y_fc_te, pred_te))), 4),
            }
        )

    fc_bundle = {
        "horizons_min": horizons,
        "feature_names": feature_names,
        "models": fc_models,
        "q05_residuals": q05_res,
        "q95_residuals": q95_res,
    }
    joblib.dump(fc_bundle, MODELS_DIR / "forecast_refined_bundle.joblib", compress=3)

    refined_report = {
        "test_metrics": refined_eval["test_metrics"],
        "per_appliance": refined_eval["per_appliance"],
        "forecast_comparison": fc_comparison,
        "train_time_s": round(time.time() - t0, 2),
    }
    (MODELS_DIR / "refined_report.json").write_text(json.dumps(refined_report, indent=2), encoding="utf-8")
    print(f"    Refined HGBR: macro_mae={refined_eval['test_metrics']['macro_mae_kw']} kW, macro_f1={refined_eval['test_metrics']['macro_state_f1']}")

    # --- Anomaly Detection Bundle ---
    print("[4/5] Training IsolationForest Anomaly Detector...")
    anom_cols = [
        "aggregate_kw",
        "aggregate_kvar",
        "aggregate_kva",
        "aggregate_pf",
        "aggregate_voltage_v",
        "aggregate_hz",
        "kw_diff_1m",
        "kw_std_15m",
        "volt_droop",
    ]
    scaler = StandardScaler()
    X_anom = scaler.fit_transform(X_clean[anom_cols].iloc[:split_idx].fillna(0.0))
    iso = IsolationForest(n_estimators=100, contamination=0.02, random_state=42)
    iso.fit(X_anom)
    joblib.dump(
        {"feature_names": anom_cols, "scaler": scaler, "model": iso},
        MODELS_DIR / "anomaly_refined_bundle.joblib",
        compress=3,
    )


def train_plugload_classifier() -> None:
    """Train single-device PlugLoad classifier from VOLTEX_NILM train_ready.csv + real Dell G15 DB readings."""
    print("[5/5] Training Single-Device PlugLoad Classifier (including Dell G15 Laptop)...")
    tr_path = VOLTEX_ROOT / "dataset" / "processed" / "train_ready.csv"
    df = pd.read_csv(tr_path)

    feat_cols = [
        "voltage_v",
        "current_a",
        "active_power_w",
        "apparent_power_va",
        "reactive_power_var",
        "power_factor",
        "p_roll_mean_5s",
        "p_roll_mean_10s",
        "p_roll_mean_30s",
    ]
    df = df.dropna(subset=feat_cols + ["appliance_category"]).copy()
    X_pl = df[feat_cols].to_numpy(dtype=np.float32)
    y_pl = df["appliance_category"].astype(str).to_numpy()

    # Augment with real measured Dell G15 Laptop rows from voltix_energy.db (when active > 10W)
    if DB_PATH.exists():
        conn = sqlite3.connect(DB_PATH)
        db_df = pd.read_sql_query(
            """
            SELECT em4m_v1 AS voltage_v, em4m_i1 AS current_a,
                   total_kw * 1000.0 AS active_power_w,
                   em4m_kva * 1000.0 AS apparent_power_va,
                   ABS(em4m_kvar) * 1000.0 AS reactive_power_var,
                   em4m_pf AS power_factor
            FROM telemetry_readings
            WHERE total_kw >= 0.015 AND em4m_v1 > 100.0
            ORDER BY timestamp_ms
            """,
            conn,
        )
        conn.close()
        if len(db_df) >= 20:
            db_df["p_roll_mean_5s"] = db_df["active_power_w"].rolling(2, min_periods=1).mean()
            db_df["p_roll_mean_10s"] = db_df["active_power_w"].rolling(4, min_periods=1).mean()
            db_df["p_roll_mean_30s"] = db_df["active_power_w"].rolling(10, min_periods=1).mean()
            X_db = db_df[feat_cols].to_numpy(dtype=np.float32)
            # Subsample up to 600 real Dell G15 rows so class balance matches PlugLoad categories
            if len(X_db) > 600:
                idx = np.linspace(0, len(X_db) - 1, 600, dtype=int)
                X_db = X_db[idx]
            y_db = np.array(["Laptop (Dell G15)"] * len(X_db))
            X_pl = np.vstack([X_pl, X_db])
            y_pl = np.concatenate([y_pl, y_db])
            print(f"    Included {len(X_db)} real Dell G15 bench telemetry rows from voltix_energy.db")

    clf = HistGradientBoostingClassifier(max_iter=150, max_depth=6, learning_rate=0.07, random_state=42)
    clf.fit(X_pl, y_pl)

    joblib.dump(
        {"feature_names": feat_cols, "model": clf, "classes": list(clf.classes_)},
        MODELS_DIR / "plugload_classifier_bundle.joblib",
        compress=3,
    )
    print(f"    Saved models/plugload_classifier_bundle.joblib (classes: {list(clf.classes_)})")


if __name__ == "__main__":
    import sys
    if "--train-only" in sys.argv and (DATASET_DIR / "nilm_full.csv").exists():
        print("[1/5] Using existing dataset/nilm_full.csv...", flush=True)
        df_full = pd.read_csv(DATASET_DIR / "nilm_full.csv")
    else:
        df_full = build_dataset()
    train_nilm_models(df_full)
    train_plugload_classifier()
    print("All datasets and models prepared successfully.", flush=True)
