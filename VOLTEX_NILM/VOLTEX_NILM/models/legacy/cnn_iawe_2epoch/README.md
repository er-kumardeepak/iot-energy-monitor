# Stage 7 - 1D CNN / Seq2Point (TRAINED)

Gate status: **OPEN - model trained**. See `metrics.json` for the full record.

## What this model is
A sequence-to-point 1D CNN: it takes a 120 s window of measured whole-home active power (`mains_w`, 1 Hz) and
outputs the power of the target appliance at the end of that window.

- source: iAWE (Zenodo 24361973) - measured aggregate mains, 1 Hz
- targets: fridge_w
- parameters: 27,393
- windows: train 8,000 (of 73,017), val 15,688, test 15,693
- split: chronological, per continuous run, window-ending sample, 1-window guard band at boundaries

## Test-set results (held-out time, unseen samples)
| target | metric | CNN | constant baseline | ridge baseline |
|---|---|---:|---:|---:|
| fridge_w | MAE (W) | 37.09 | 42.24 | 42.36 |
| fridge_w | RMSE (W) | 45.69 | 46.58 | 47.10 |
| fridge_w | on/off F1 | 0.777 | 0.777 | 0.777 |
| fridge_w | R² | 0.038 | - | - |

## Honest limitations
- This is **not** a fan/bulb model. The iAWE archive meters mains, fridge, two
  air conditioners, washing machine, laptop, iron, kitchen outlets, TV, water
  filter and water motor - there is no fan channel and no lighting channel, so a
  fan+bulb target could not be trained from any located public source.
- The architecture and trainer are target-agnostic: point `--targets` at
  `fan_w` / `bulb_w` after recording the installation with
  `scripts/collect_load_data.py`.
- fan_count (0-7) and bulb_count (0-5) remain untrained; no data records counts.
- Single home, single climate (New Delhi), 2013 - transfer to another site is
  not demonstrated by these numbers.

## Files
`model.pt` (weights + normalisation), `metrics.json`, `metadata.json`, `training_curve.png`, `loss_curve.png`.
