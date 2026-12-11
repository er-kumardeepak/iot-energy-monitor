# NILM model - fan_count (seq2point)

Sequence-to-point power disaggregation: measured whole-home active power
(`mains_w`, 10 s blocks) over a 180 s window
-> appliance power at the last block.

- target: `fan_count` (sub-metered, measured)
- parameters: 27,393
- windows: train 8,000 (of 34,082), val 7,843, test 7,402
- split: whole 10 s-block segments assigned chronologically; windows only inside a segment; test untouched during tuning
- seed: 0, epochs: 12

## Held-out test metrics

| model | MAE W | RMSE W | R2 | ON precision | ON recall | ON F1 | kWh predicted |
|---|---:|---:|---:|---:|---:|---:|---:|
| CNN | 0.86 | 1.12 | 0.331 | 0.000 | 0.000 | 0.000 | 0.208 |
| constant | 1.18 | 1.40 | -0.053 | 0.000 | 0.000 | 0.000 | 0.252 |
| ridge | 1.13 | 1.34 | 0.031 | 0.000 | 0.000 | 0.000 | 0.248 |

Actual energy on the evaluated test ends: 0.213 kWh over 123.37 h; predicted energy error -2.44 %.

## Files
`model.pt` (weights, architecture id, window, normalisation), `metrics.json`,
`metadata.json`, `training_curve.png`, `predictions.png`.
