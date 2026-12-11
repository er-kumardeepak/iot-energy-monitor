# NILM model - laptop_computer_w (seq2point)

Sequence-to-point power disaggregation: measured whole-home active power
(`mains_w`, 10 s blocks) over a 180 s window
-> appliance power at the last block.

- target: `laptop_computer_w` (sub-metered, measured)
- parameters: 27,393
- windows: train 12,000 (of 12,576), val 2,732, test 2,704
- split: whole 10 s-block segments assigned chronologically; windows only inside a segment; test untouched during tuning
- seed: 0, epochs: 11

## Held-out test metrics

| model | MAE W | RMSE W | R2 | ON precision | ON recall | ON F1 | kWh predicted |
|---|---:|---:|---:|---:|---:|---:|---:|
| CNN | 21.33 | 23.99 | -0.151 | 0.751 | 1.000 | 0.858 | 1.613 |
| constant | 21.40 | 24.00 | -0.152 | 0.751 | 1.000 | 0.858 | 1.612 |
| ridge | 21.26 | 23.85 | -0.138 | 0.751 | 1.000 | 0.858 | 1.611 |

Actual energy on the evaluated test ends: 1.219 kWh over 45.07 h; predicted energy error +32.36 %.

## Files
`model.pt` (weights, architecture id, window, normalisation), `metrics.json`,
`metadata.json`, `training_curve.png`, `predictions.png`.
