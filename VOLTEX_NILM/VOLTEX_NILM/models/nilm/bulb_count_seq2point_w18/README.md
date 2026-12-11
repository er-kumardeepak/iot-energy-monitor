# NILM model - bulb_count (seq2point)

Sequence-to-point power disaggregation: measured whole-home active power
(`mains_w`, 10 s blocks) over a 180 s window
-> appliance power at the last block.

- target: `bulb_count` (sub-metered, measured)
- parameters: 27,393
- windows: train 8,000 (of 34,082), val 7,843, test 7,402
- split: whole 10 s-block segments assigned chronologically; windows only inside a segment; test untouched during tuning
- seed: 0, epochs: 12

## Held-out test metrics

| model | MAE W | RMSE W | R2 | ON precision | ON recall | ON F1 | kWh predicted |
|---|---:|---:|---:|---:|---:|---:|---:|
| CNN | 0.63 | 0.82 | 0.566 | 0.000 | 0.000 | 0.000 | 0.262 |
| constant | 1.04 | 1.27 | -0.047 | 0.000 | 0.000 | 0.000 | 0.219 |
| ridge | 0.87 | 1.13 | 0.175 | 0.000 | 0.000 | 0.000 | 0.221 |

Actual energy on the evaluated test ends: 0.252 kWh over 123.37 h; predicted energy error +4.22 %.

## Files
`model.pt` (weights, architecture id, window, normalisation), `metrics.json`,
`metadata.json`, `training_curve.png`, `predictions.png`.
