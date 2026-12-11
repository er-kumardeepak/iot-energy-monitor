# NILM model - fan_power_w (seq2point)

Sequence-to-point power disaggregation: measured whole-home active power
(`mains_w`, 10 s blocks) over a 180 s window
-> appliance power at the last block.

- target: `fan_power_w` (sub-metered, measured)
- parameters: 27,393
- windows: train 8,000 (of 34,082), val 7,843, test 7,402
- split: whole 10 s-block segments assigned chronologically; windows only inside a segment; test untouched during tuning
- seed: 0, epochs: 12

## Held-out test metrics

| model | MAE W | RMSE W | R2 | ON precision | ON recall | ON F1 | kWh predicted |
|---|---:|---:|---:|---:|---:|---:|---:|
| CNN | 50.83 | 66.01 | 0.353 | 0.830 | 1.000 | 0.907 | 13.009 |
| constant | 70.51 | 83.96 | -0.047 | 0.828 | 1.000 | 0.906 | 14.497 |
| ridge | 67.21 | 80.45 | 0.039 | 0.828 | 1.000 | 0.906 | 14.273 |

Actual energy on the evaluated test ends: 12.313 kWh over 123.37 h; predicted energy error +5.65 %.

## Files
`model.pt` (weights, architecture id, window, normalisation), `metrics.json`,
`metadata.json`, `training_curve.png`, `predictions.png`.
