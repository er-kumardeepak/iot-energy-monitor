# NILM inference validation

Each selected model was re-loaded from disk and run on its held-out test
split (the same split used for the final test metrics). No retraining or
tuning happens here.

| target | component | window s | test rows | finite | non-negative | max W | status |
|---|---|---:|---:|---:|---:|---:|---|
| air_conditioner_m5_w | ridge | 180 | 455 | 455 | 455 | 1924.6 | pass |
| air_conditioner_w | seq2point | 180 | 444 | 444 | 444 | 1852.2 | pass |
| bulb_count | seq2point | 180 | 7,402 | 7,402 | 7,402 | 5.7 | pass |
| bulb_power_w | seq2point | 180 | 7,402 | 7,402 | 7,402 | 268.2 | pass |
| fan_count | seq2point | 180 | 7,402 | 7,402 | 7,402 | 4.2 | pass |
| fan_power_w | seq2point | 180 | 7,402 | 7,402 | 7,402 | 272.6 | pass |
| fridge_w | seq2point | 300 | 4,093 | 4,093 | 4,093 | 142.6 | pass |
| laptop_computer_w | seq2point | 180 | 2,704 | 2,704 | 2,704 | 43.0 | pass |
| television_w | seq2point | 180 | 462 | 462 | 462 | 74.1 | pass |
| water_filter_w | gru | 180 | 1,459 | 1,459 | 1,459 | 0.8 | pass |

Overall: **all selected models produce finite, non-negative predictions**.

## Contract used by `predict_nilm.py --input`

- CSV with `block_start_s` (unix seconds, 10 s block start) and `mains_w`;
- whole-home measured active power only - no appliance label, no target
  power, no other unavailable-at-inference field;
- a window is formed only from consecutive 10 s blocks; holes are skipped;
- output rows are window-end timestamps with one power estimate per target;
- estimates are clipped to >= 0 W.

This output is an energy-monitoring estimate, not a safety or protection
function.
