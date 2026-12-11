# Training dataset readiness (Stage 2 + Stage 4)

Source: `dataset/processed/clean_dataset.csv` (unchanged).
Output: `dataset/processed/train_ready.csv` — 13,293 rows x 77 columns.

## Defects found and handled

- Duplicate-export recordings excluded from training: 528 rows.
- `invalid_reason` is empty in every row and is dropped from the model config.
- Sensor range violations flagged (PF outside (0,1] or P > S): 0 rows (kept, flagged).
- Idle / standby rows kept as real measurements: 2,005 rows.
- Rows dropped for missing window history: 579.
- `wall_clock_s` wraps with no date field; only used for chronological ordering, never as a feature.

## Sampling interval

- Median 4.00 s, mean 4.82 s, min 4 s, max 9 s per recording.
- This dataset is ~9 s per sample, not the 1 s Selec meter rate. Rolling windows are time-based so the model transfers to 1 s data.

## Splits (chronological by independent recording)

```
appliance_category   CPU  Kettle  Laptop  Monitor  Network switch  Printer  Projector
split                                                                                
test                 184      92     644      552             184      184        368
train               1288     644    2369     1724             552     1288       1288
val                  368     184     368      276             184      368        184
```

## Label availability (Stage 1 verdict)

| Target | Status |
|---|---|
| `appliance_category` (7 classes) | available, trainable |
| appliance `active_power_w` | available, trainable |
| `appliance_on` (on vs standby) | available, trainable |
| `fan_count` 0-7 | **missing** - no fan labels in dataset |
| `bulb_count` 0-5 | **missing** - no bulb labels in dataset |
| `fan_power_w` / `bulb_power_w` | **missing** - no per-appliance ground truth |
| `heater_power_w` / `ac_power_w` / `motor_power_w` | **missing** - no such classes |

Every recording contains exactly one device, so there is no aggregate
multi-load signal from which fan/bulb counts could be learned. Creating them
would be fabricating ground truth, which is explicitly forbidden.

- Classifier features: 49
- Regressor features: 37
