# Stage 2 — Cleaning and preprocessing summary

Input: `dataset\raw\Plugload-dataset-master\pldata.csv` → output `dataset/processed/clean_dataset.csv` (14,400 rows × 60 columns).

## Renamed electrical features

| Source | New name | Unit |
|---|---|---|
| `v` | `voltage_v` | V |
| `i` | `current_a` | A |
| `p` | `active_power_w` | W |
| `s` | `apparent_power_va` | VA |
| `q` | `reactive_power_var` | var |
| `pf` | `power_factor` | ratio |
| `ithd` | `current_thd` | A (harmonic current vector norm, NOT %) |
| `vthd` | `voltage_thd` | V (harmonic voltage vector norm, NOT %) |
| `ih3..ih29` | `current_harmonic_3_a .. current_harmonic_29_a` | A (scale unverified) |
| `vh3..vh29` | `voltage_harmonic_3_v .. voltage_harmonic_29_v` | V (scale unverified) |

`ithd` and `vthd` are kept as `current_thd` / `voltage_thd` as requested, but they are **vector norms of the harmonic magnitudes, not percentages** — see the definitions block in `config/feature_config.json`.

## Task results

1. **Timestamps parsed**: all 600 recordings, 24 samples each, `timestamp_s` relative to each recording's first sample (0–211 s). No cross-recording timeline was built and no interpolation was applied.
2. **Identifiers preserved**: `recording_id`, `device_name`, `devicenumber`, `source_file`, `State`, `Status`, `voltagerange` — 70 devices, 600 recordings.
3. **Missing / non-numeric**: 0 non-numeric cells in pldata.csv after coercion; 0 rows with a missing core feature. The only non-numeric tokens in the whole dataset (`'<value> LG'` in raw power factor) are recorded in `raw_power_factor` and `pf_lagging_flag`.
4. **Invalid rows removed from training**: 0 (reasons: none). Zero-current standby rows are deliberately kept — they are real measurements, not errors.
5. **Valid electrical variation preserved**: 14,400 rows retained; no clipping, winsorising or smoothing applied.
6. **Duplicate exports identified**: 22 recordings flagged via `is_duplicate_export` / `duplicate_of` and excluded from training by `use_for_training`. 13,872 rows remain trainable. Identical *rows* inside a recording were kept.
7. **Labels encoded**: `appliance_code` 0–6 for CPU, Kettle, Laptop, Monitor, Network switch, Printer, Projector (alphabetical).
8. **Class imbalance**: see the table below.
9. **Units verified**: power columns are already W / VA / var; S vs V·I mean relative error 0.0075. No rescaling was required.
10. **Outputs saved** under `dataset/processed/`, `config/` and `preprocessing/`.

## Class distribution

| Category | Rows | Recordings | Devices | Zero-current rows | Row share | vs smallest |
|---|---|---|---|---|---|---|
| CPU | 1,920 | 80 | 10 | 360 | 13.3% | 2.00× |
| Kettle | 960 | 40 | 10 | 0 | 6.7% | 1.00× |
| Laptop | 3,840 | 160 | 10 | 323 | 26.7% | 4.00× |
| Monitor | 2,880 | 120 | 10 | 802 | 20.0% | 3.00× |
| Network switch | 960 | 40 | 10 | 1 | 6.7% | 1.00× |
| Printer | 1,920 | 80 | 10 | 262 | 13.3% | 2.00× |
| Projector | 1,920 | 80 | 10 | 202 | 13.3% | 2.00× |

Laptop is the largest class and Kettle / Network switch the smallest (4.00×). Use class weighting or stratified splits when training; do not resample before the split.

## Feature configurations

- **Config A (Raspberry Pi / Selec meter, deployed)**: 6 features — `voltage_v`, `current_a`, `active_power_w`, `power_factor`, `apparent_power_va`, `reactive_power_var`
- **Config B (extended signatures)**: 36 features — Config A plus 28 harmonic magnitudes and the two harmonic-norm columns.

## Anti-leakage guarantees

- filename, device name, devicenumber, Type, Status, State, voltagerange, appliance_category and appliance_code are never model inputs.
- Recordings are not concatenated into a continuous timeline; timestamp_s is relative to each recording.
- No 5 s -> 1 s interpolation is performed.
- Duplicate exports are excluded via use_for_training, not by deleting rows.

