# NILM model - television_w (seq2point)

Sequence-to-point power disaggregation: measured whole-home active power
(`mains_w`, 10 s blocks) over a 180 s window
-> appliance power at the last block.

- target: `television_w` (sub-metered, measured)
- parameters: 27,393
- windows: train 2,107 (of 2,107), val 443, test 462
- split: whole 10 s-block segments assigned chronologically; windows only inside a segment; test untouched during tuning
- seed: 0, epochs: 8

## Held-out test metrics

| model | MAE W | RMSE W | R2 | ON precision | ON recall | ON F1 | kWh predicted |
|---|---:|---:|---:|---:|---:|---:|---:|
| CNN | 1.17 | 1.87 | -0.097 | 1.000 | 1.000 | 1.000 | 0.568 |
| constant | 1.20 | 1.93 | -0.167 | 1.000 | 1.000 | 1.000 | 0.569 |
| ridge | 1.19 | 1.91 | -0.149 | 1.000 | 1.000 | 1.000 | 0.569 |

Actual energy on the evaluated test ends: 0.564 kWh over 7.70 h; predicted energy error +0.71 %.

## Files
`model.pt` (weights, architecture id, window, normalisation), `metrics.json`,
`metadata.json`, `training_curve.png`, `predictions.png`.
