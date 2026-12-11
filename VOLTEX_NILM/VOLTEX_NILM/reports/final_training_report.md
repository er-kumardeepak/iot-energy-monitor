# VOLTIX.AI — final training report

All numbers below come from scripts that were actually executed. Nothing is estimated.

## 1. Dataset verdict

| Item | Value |
|---|---|
| Source | `Plugload-dataset-master/pldata.csv` (unchanged) |
| Rows | 14,400 (600 recordings × 24 samples) |
| Usable for training | 13,293 rows after window warm-up |
| Devices / recordings | 70 / 600 |
| Sampling interval | median 9.17 s (not 1 s, not 50 Hz) |
| Missing values | 0 in all electrical columns |
| Duplicates | 528 rows from 22 duplicate-export recordings excluded |
| Non-numeric tokens | `'<value> LG'` in raw PF, normalised during Stage 2 |
| File type | **single-appliance** recordings, not aggregate combined loads |

Defects repaired in `scripts/preprocess.py`: duplicate-export rows excluded,
empty `invalid_reason` dropped, out-of-range PF and `P > S` sensor violations
flagged, `wall_clock_s` restricted to ordering only, rolling features made
time-based and never crossing recording boundaries.

## 2. Splits

Devices (not rows) were split 70/15/15 stratified by category, so no physical
device appears in two splits and every category is present in each split.
Windows therefore never leak across train/val/test.

## 3. Results on held-out devices (`reports/model_comparison.csv`)

| Metric | Random Forest | XGBoost |
|---|---|---|
| Category accuracy | 0.4615 | **0.5679** |
| Category macro-F1 | 0.5136 | **0.6171** |
| Category MAE (classes) | 1.347 | **1.029** |
| Macro precision | 0.552 | **0.679** |
| Macro recall | 0.528 | **0.637** |
| On/standby accuracy | **0.8614** | 0.8542 |
| Power MAE (W) | **4.00** | 4.16 |
| Power RMSE (W) | 11.25 | **10.61** |
| Power R² | 0.9949 | **0.9955** |
| Training time (s) | 26.45 | **7.22** |
| Inference latency, 1 row (ms) | 73.7 | **1.38** |
| Model size (bytes) | 115,496,059 | **3,644,867** |

Per-category accuracy (XGBoost): Kettle 1.00, Printer 0.875, CPU 0.734,
Monitor 0.678, Projector 0.459, Laptop 0.416, Network switch 0.299.

**Honest reading of these numbers.** Category accuracy is 46–57%, not 95%.
The devices were never seen during training and several categories have
overlapping electrical signatures (laptop vs CPU, network switch vs projector).
The power regressor's R² ≈ 0.995 is expected and not a NILM achievement: the
target is the appliance's own measured power, and the model reconstructs it from
voltage, current, power factor and harmonics, which is close to the identity
P = V·I·PF. Real disaggregation accuracy cannot be claimed from this dataset.

## 4. Stage 7 (CNN / Seq2Point)

Not trained. Gate in `scripts/train_cnn.py` returned CLOSED: no aggregate
multi-load recordings, 24 samples per session (shorter than the smallest 30 s
window candidate), and no per-appliance labels inside a combined window.
`models/cnn/README.md` lists the data required to open the gate.

## 5. Energy (Stage 8, `reports/energy_summary.md`)

Measured energy over recorded time only: **1.5611 kWh / 17.02 h**. Gaps above
3× the median interval are excluded and reported separately (0 kWh here).
Largest consumer: Kettle 0.986 kWh (970.8 W average).

## 6. Selected model (Stage 10)

**XGBoost** — selected on macro-F1 first, then power R², then latency
(`reports/best_model_selection.md`). It is 32× smaller and ~53× faster per row
than the Random Forest, which matters on a Raspberry Pi 4. Copied to
`models/best_model/` with feature order and I/O contract in `metadata.json`.

## 7. Not produced, and why

- `fan_count` / `bulb_count` models: no labels exist in any CSV.
- `fan_power_w` / `bulb_power_w` / heater / AC / motor models: no ground truth.
- Frequency graphs: the meter dataset has no frequency column.
- 50 Hz note: the 50 Hz mains frequency is not a sampling rate; all graphs use
  the measured ~9.2 s interval.

## 8. Generated files

`dataset/processed/train_ready.csv`, `config/model_features.json`,
`models/{random_forest,xgboost,best_model,cnn}/`,
`reports/{training_dataset_quality.md,model_comparison.csv,best_model_selection.md,energy_report.csv,energy_summary.csv,energy_summary.md,final_training_report.md}`,
graphs `reports/graphs/01–22` plus `eval_*` plots, `requirements.txt`, `README.md`.
