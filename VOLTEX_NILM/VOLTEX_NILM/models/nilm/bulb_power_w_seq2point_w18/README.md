# NILM model - bulb_power_w (seq2point)

Sequence-to-point power disaggregation: measured whole-home active power
(`mains_w`, 10 s blocks) over a 180 s window
-> appliance power at the last block.

- target: `bulb_power_w` (sub-metered, measured)
- parameters: 27,393
- windows: train 8,000 (of 34,082), val 7,843, test 7,402
- split: whole 10 s-block segments assigned chronologically; windows only inside a segment; test untouched during tuning
- seed: 0, epochs: 12

## Held-out test metrics

| model | MAE W | RMSE W | R2 | ON precision | ON recall | ON F1 | kWh predicted |
|---|---:|---:|---:|---:|---:|---:|---:|
| CNN | 21.37 | 33.10 | 0.593 | 0.804 | 0.991 | 0.888 | 4.919 |
| constant | 35.54 | 52.18 | -0.011 | 0.788 | 1.000 | 0.882 | 4.769 |
| ridge | 32.17 | 47.28 | 0.170 | 0.790 | 0.981 | 0.876 | 4.879 |

Actual energy on the evaluated test ends: 5.443 kWh over 123.37 h; predicted energy error -9.62 %.

## Files
`model.pt` (weights, architecture id, window, normalisation), `metrics.json`,
`metadata.json`, `training_curve.png`, `predictions.png`.
