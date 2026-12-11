# NILM model - water_filter_w (gru)

Sequence-to-point power disaggregation: measured whole-home active power
(`mains_w`, 10 s blocks) over a 180 s window
-> appliance power at the last block.

- target: `water_filter_w` (sub-metered, measured)
- parameters: 29,873
- windows: train 6,681 (of 6,681), val 1,420, test 1,459
- split: whole 10 s-block segments assigned chronologically; windows only inside a segment; test untouched during tuning
- seed: 0, epochs: 9

## Held-out test metrics

| model | MAE W | RMSE W | R2 | ON precision | ON recall | ON F1 | kWh predicted |
|---|---:|---:|---:|---:|---:|---:|---:|
| CNN | 0.76 | 4.45 | -0.002 | 0.000 | 0.000 | 0.000 | 0.016 |
| constant | 0.84 | 4.44 | -0.001 | 0.000 | 0.000 | 0.000 | 0.018 |
| ridge | 0.85 | 4.44 | -0.001 | 0.000 | 0.000 | 0.000 | 0.018 |

Actual energy on the evaluated test ends: 0.020 kWh over 24.32 h; predicted energy error -23.71 %.

## Files
`model.pt` (weights, architecture id, window, normalisation), `metrics.json`,
`metadata.json`, `training_curve.png`, `predictions.png`.
