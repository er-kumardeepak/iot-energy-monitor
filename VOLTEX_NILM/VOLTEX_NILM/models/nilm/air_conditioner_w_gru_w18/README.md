# NILM model - air_conditioner_w (gru)

Sequence-to-point power disaggregation: measured whole-home active power
(`mains_w`, 10 s blocks) over a 180 s window
-> appliance power at the last block.

- target: `air_conditioner_w` (sub-metered, measured)
- parameters: 29,873
- windows: train 1,654 (of 1,654), val 337, test 444
- split: whole 10 s-block segments assigned chronologically; windows only inside a segment; test untouched during tuning
- seed: 0, epochs: 9

## Held-out test metrics

| model | MAE W | RMSE W | R2 | ON precision | ON recall | ON F1 | kWh predicted |
|---|---:|---:|---:|---:|---:|---:|---:|
| CNN | 128.75 | 236.63 | -1.274 | 1.000 | 1.000 | 1.000 | 12.182 |
| constant | 337.17 | 355.44 | -4.130 | 1.000 | 1.000 | 1.000 | 10.466 |
| ridge | 327.57 | 392.33 | -5.250 | 1.000 | 1.000 | 1.000 | 10.967 |

Actual energy on the evaluated test ends: 12.826 kWh over 7.40 h; predicted energy error -5.02 %.

## Files
`model.pt` (weights, architecture id, window, normalisation), `metrics.json`,
`metadata.json`, `training_curve.png`, `predictions.png`.
