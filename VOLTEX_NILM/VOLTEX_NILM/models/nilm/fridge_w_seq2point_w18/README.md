# NILM model - fridge_w (seq2point)

Sequence-to-point power disaggregation: measured whole-home active power
(`mains_w`, 10 s blocks) over a 180 s window
-> appliance power at the last block.

- target: `fridge_w` (sub-metered, measured)
- parameters: 27,393
- windows: train 12,000 (of 21,215), val 4,573, test 4,638
- split: whole 10 s-block segments assigned chronologically; windows only inside a segment; test untouched during tuning
- seed: 0, epochs: 12

## Held-out test metrics

| model | MAE W | RMSE W | R2 | ON precision | ON recall | ON F1 | kWh predicted |
|---|---:|---:|---:|---:|---:|---:|---:|
| CNN | 26.39 | 34.16 | 0.270 | 0.688 | 0.998 | 0.815 | 4.728 |
| constant | 39.28 | 40.55 | -0.029 | 0.687 | 1.000 | 0.814 | 4.018 |
| ridge | 39.40 | 41.08 | -0.055 | 0.687 | 1.000 | 0.814 | 3.995 |

Actual energy on the evaluated test ends: 4.542 kWh over 77.30 h; predicted energy error +4.09 %.

## Files
`model.pt` (weights, architecture id, window, normalisation), `metrics.json`,
`metadata.json`, `training_curve.png`, `predictions.png`.
