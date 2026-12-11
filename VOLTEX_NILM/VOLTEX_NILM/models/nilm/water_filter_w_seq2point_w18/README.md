# NILM model - water_filter_w (seq2point)

Sequence-to-point power disaggregation: measured whole-home active power
(`mains_w`, 10 s blocks) over a 180 s window
-> appliance power at the last block.

- target: `water_filter_w` (sub-metered, measured)
- parameters: 27,393
- windows: train 6,681 (of 6,681), val 1,420, test 1,459
- split: whole 10 s-block segments assigned chronologically; windows only inside a segment; test untouched during tuning
- seed: 0, epochs: 12

## Held-out test metrics

| model | MAE W | RMSE W | R2 | ON precision | ON recall | ON F1 | kWh predicted |
|---|---:|---:|---:|---:|---:|---:|---:|
| CNN | 0.81 | 4.41 | 0.015 | 0.000 | 0.000 | 0.000 | 0.014 |
| constant | 0.84 | 4.44 | -0.001 | 0.000 | 0.000 | 0.000 | 0.018 |
| ridge | 0.85 | 4.44 | -0.001 | 0.000 | 0.000 | 0.000 | 0.018 |

Actual energy on the evaluated test ends: 0.020 kWh over 24.32 h; predicted energy error -32.49 %.

## Files
`model.pt` (weights, architecture id, window, normalisation), `metrics.json`,
`metadata.json`, `training_curve.png`, `predictions.png`.
