# VOLTIX.AI — NILM pipeline (preprocessing, training, inference)

Non-Intrusive Load Monitoring research pipeline built on the public
PlugLoad appliance dataset. Original CSVs are never modified.

## What this dataset can and cannot do

Every recording contains **one appliance** measured by one meter, ~24 samples per
recording at a **~9.2 s** interval, 600 recordings, 70 devices, 7 categories.

| Requested target | Status |
|---|---|
| Appliance category (7 classes) | **trained** (Random Forest, XGBoost) |
| Appliance on/standby state | **trained** |
| Single-appliance active power (W) | **trained** |
| `fan_count` 0–7 | **trained (synthetic)** — see `reports/fan_bulb_data_report.md` |
| `bulb_count` 0–5 | **trained (synthetic)** — see `reports/fan_bulb_data_report.md` |
| `fan_power_w` / `bulb_power_w` | **trained (synthetic)** — see `reports/fan_bulb_data_report.md` |
| heater / AC / motor power | **not available** (no such classes) |
| Supply frequency, 1 Hz sampling | **not available** |

Fan/bulb counts require aggregate recordings with both load groups switching
together. They are not created here, because inventing ground truth is forbidden.
`scripts/train_cnn.py` records the exact data needed to unlock Stage 7.

## Layout

```
dataset/raw/                 original dataset (read-only)
dataset/processed/
  clean_dataset.csv          Stage 2 cleaned copy
  train_ready.csv            Stage 4 features + device-grouped splits
config/model_features.json   feature order, targets, leakage exclusions
models/random_forest/        joblib classifier, regressor, metrics
models/xgboost/              portable xgb json models, metrics
models/best_model/           selected winner + metadata (used by predict.py)
models/cnn/                  Stage 7 gate report (no model trained)
reports/                     dataset, quality, comparison, energy reports + graphs
scripts/                     pipeline entry points
```

## Run order

```bash
python scripts/01_inspect_dataset.py     # Stage 1 (existing)
python scripts/02_preprocess.py          # Stage 2  -> clean_dataset.csv
python scripts/03_analyze_and_plot.py     # Stage 3  -> graphs 01-17
python scripts/preprocess.py             # Stage 4  -> train_ready.csv + config
python scripts/train_random_forest.py    # Stage 5
python scripts/train_xgboost.py          # Stage 6
python scripts/train_cnn.py              # Stage 7 (gate: closed, documented)
python scripts/evaluate.py               # Stages 9-10 -> comparison + best_model
python scripts/calculate_energy.py       # Stage 8
python scripts/visualize.py              # remaining Stage 3 graphs 18-22
```

## Inference on the Raspberry Pi 4

```python
from scripts.predict import NILMPredictor

nilm = NILMPredictor()                 # loads models/best_model (XGBoost)
out = nilm.predict(recent_rows)         # last 30 s of 1 Hz meter rows, oldest first
# {'appliance_category': 'Kettle', 'appliance_confidence': 0.97,
#  'estimated_appliance_power_w': 1810.4, 'unclassified_power_w': 0.0, ...}
```

`recent_rows` must be one continuous session, oldest first, with `voltage_v`,
`current_a`, `active_power_w`, `apparent_power_va`, `reactive_power_var`,
`power_factor`, `current_thd`, `voltage_thd` and (optionally) harmonics.

ML output is advisory only and is kept separate from electrical overload
protection. No dashboard or Modbus code is modified by this pipeline.

## Verify

```bash
python scripts/predict.py        # prints one JSON prediction from real rows
```
