# NILM model - air_conditioner_m5_w (gru)

Sequence-to-point power disaggregation: measured whole-home active power
(`mains_w`, 10 s blocks) over a 180 s window
-> appliance power at the last block.

- target: `air_conditioner_m5_w` (sub-metered, measured)
- parameters: 29,873
- windows: train 1,848 (of 1,848), val 340, test 455
- split: whole 10 s-block segments assigned chronologically; windows only inside a segment; test untouched during tuning
- seed: 0, epochs: 7

## Held-out test metrics

| model | MAE W | RMSE W | R2 | ON precision | ON recall | ON F1 | kWh predicted |
|---|---:|---:|---:|---:|---:|---:|---:|
| CNN | 600.22 | 771.70 | -0.052 | 1.000 | 1.000 | 1.000 | 9.082 |
| constant | 688.56 | 830.20 | -0.218 | 1.000 | 1.000 | 1.000 | 10.547 |
| ridge | 422.25 | 629.90 | 0.299 | 1.000 | 0.989 | 0.994 | 8.673 |

Actual energy on the evaluated test ends: 7.883 kWh over 7.58 h; predicted energy error +15.22 %.

## Files
`model.pt` (weights, architecture id, window, normalisation), `metrics.json`,
`metadata.json`, `training_curve.png`, `predictions.png`.
