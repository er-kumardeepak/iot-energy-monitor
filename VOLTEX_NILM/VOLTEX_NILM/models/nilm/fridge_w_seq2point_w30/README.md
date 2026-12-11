# NILM model - fridge_w (seq2point)

Sequence-to-point power disaggregation: measured whole-home active power
(`mains_w`, 10 s blocks) over a 300 s window
-> appliance power at the last block.

- target: `fridge_w` (sub-metered, measured)
- parameters: 27,393
- windows: train 12,000 (of 18,170), val 3,700, test 4,093
- split: whole 10 s-block segments assigned chronologically; windows only inside a segment; test untouched during tuning
- seed: 0, epochs: 8

## Held-out test metrics

| model | MAE W | RMSE W | R2 | ON precision | ON recall | ON F1 | kWh predicted |
|---|---:|---:|---:|---:|---:|---:|---:|
| CNN | 28.27 | 35.80 | 0.236 | 0.663 | 0.999 | 0.797 | 4.134 |
| constant | 40.10 | 41.28 | -0.016 | 0.663 | 1.000 | 0.797 | 3.529 |
| ridge | 40.14 | 41.71 | -0.038 | 0.663 | 1.000 | 0.797 | 3.504 |

Actual energy on the evaluated test ends: 3.888 kWh over 68.22 h; predicted energy error +6.33 %.

## Files
`model.pt` (weights, architecture id, window, normalisation), `metrics.json`,
`metadata.json`, `training_curve.png`, `predictions.png`.
