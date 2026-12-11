# NILM model - fridge_w (gru)

Sequence-to-point power disaggregation: measured whole-home active power
(`mains_w`, 10 s blocks) over a 300 s window
-> appliance power at the last block.

- target: `fridge_w` (sub-metered, measured)
- parameters: 29,873
- windows: train 12,000 (of 18,170), val 3,700, test 4,093
- split: whole 10 s-block segments assigned chronologically; windows only inside a segment; test untouched during tuning
- seed: 0, epochs: 10

## Held-out test metrics

| model | MAE W | RMSE W | R2 | ON precision | ON recall | ON F1 | kWh predicted |
|---|---:|---:|---:|---:|---:|---:|---:|
| CNN | 28.70 | 34.54 | 0.289 | 0.667 | 0.996 | 0.799 | 3.553 |
| constant | 40.10 | 41.28 | -0.016 | 0.663 | 1.000 | 0.797 | 3.529 |
| ridge | 40.14 | 41.71 | -0.038 | 0.663 | 1.000 | 0.797 | 3.504 |

Actual energy on the evaluated test ends: 3.888 kWh over 68.22 h; predicted energy error -8.63 %.

## Files
`model.pt` (weights, architecture id, window, normalisation), `metrics.json`,
`metadata.json`, `training_curve.png`, `predictions.png`.
