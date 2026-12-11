# Stage 1 — Raw dataset inspection report

Source: `dataset/raw/Plugload-dataset-master/pldata.csv` (read-only raw copy under `dataset/raw/`).

## 1. Inventory

- Consolidated file: **pldata.csv**, 14,400 rows × 44 columns (36 electrical + 8 metadata).
- Individual recording files: **600** headerless CSVs in 70 device folders.
- Distinct recordings: **600**, each exactly 24 samples → 600 × 24 = 14,400 rows.
- Physical devices: **70** (devicenumber 1-70, 10 per category).
- Appliance categories: **7**.
- Nominal voltage conditions: **4** (V200, V210, V220, V230), 150 recordings each.
- 597 of the 600 recordings match their raw file to rounding (≤0.02); 2 differ in one cell (see §9) and 1 (printer p9, V230) does not match its raw file at all.

## 2. Column layout

`pldata.csv`: `v,i,p,s,q,pf,ih3,ih5,…,ih29,ithd,vh3,vh5,…,vh29,vthd` followed by `filename,device,device name,voltagerange,Status,devicenumber,State,Type`.

Individual files are headerless, 41 fields per row: `hour,minute,second,<empty>,` then the same 36 electrical columns in the same order, then a trailing empty field. The empty 4th field is unused in all 600 files. Full mapping in `reports/column_mapping.json`.

## 3. Electrical units and definitions

| Column | Meaning | Unit | Notes |
|---|---|---|---|
| v | RMS voltage | V | 194.9–234.4 V, matches band label |
| i | RMS current | A | 0–7.864 A |
| p | active power | W | 0–1737.3 W |
| s | apparent power | VA | 0–1782.4 VA; S ≈ V·I (mean error 0.75 %) |
| q | reactive power | var | fundamental Q, **not** sqrt(S²−P²) |
| pf | power factor | – | 0.002–1.000, equals P/S |
| ih3…ih29 | odd current harmonics | A (scale unverified) | harmonic order 3–29 |
| vh3…vh29 | odd voltage harmonics | V (scale unverified) | harmonic order 3–29 |
| ithd | current THD column | **magnitude, not %** | equals ‖ih‖₂ |
| vthd | voltage THD column | **magnitude, not %** | equals ‖vh‖₂, reaches 746.8 |

## 4. Appliance categories and class distribution (rows / recordings / devices)

| Type | Category | Rows | Share | Recordings | Devices | States |
|---|---|---|---|---|---|---|
| 1 | CPU | 1,920 | 13.3% | 80 | 10 | on (State 1), sl (State 2) |
| 2 | Laptop | 3,840 | 26.7% | 160 | 10 | on (State 3), sl (State 4) |
| 3 | monitor | 2,880 | 20.0% | 120 | 10 | fb (State 5), mb (State 5), sl (State 6) |
| 4 | printer | 1,920 | 13.3% | 80 | 10 | on (State 7), sl (State 8) |
| 5 | Ketlles | 960 | 6.7% | 40 | 10 | on (State 9) |
| 6 | Switches | 960 | 6.7% | 40 | 10 | on (State 10) |
| 7 | projector | 1,920 | 13.3% | 80 | 10 | on (State 11), sl (State 12) |

Largest class (Laptop) is 4.0× the smallest (Kettle, Switch). Row counts are balanced across voltage bands (3,600 rows each) but imbalanced across categories.

## 5. Operating states

`Status` has 4 codes and `State` 12 codes. They are category-specific:

| Status | Meaning (inferred) | Rows | State codes |
|---|---|---|---|
| on | powered on / active | 6,720 | 1, 3, 7, 9, 10, 11 |
| sl | standby or sleep | 5,760 | 2, 4, 6, 8, 12 |
| mb | medium brightness | 960 | 5 |
| fb | full brightness | 960 | 5 |

`State` is *not* a global state taxonomy: monitor `fb` and `mb` both map to State 5, so (Type, State) or (Category, Status) is the safe state key. Kettle and Switch only have an `on` state.

## 6. Recording durations and timestamp intervals

- Each recording: 24 samples. Duration 95–211 s (median 96 s).
- All recordings have strictly increasing timestamps: True.
- Observed intervals (s): {4: 7696, 5: 3897, 6: 577, 7: 56, 8: 1305, 9: 268, 32: 1} — mean 4.86 s, median 4 s.
- The nominal 5 s interval is only approximate because timestamps are stored to whole seconds; one 32 s gap exists (clock minute boundary). There is no date field, so recordings from different days cannot be placed on a shared absolute timeline.

## 7. Duplicates

- Exact duplicate rows on the 36 electrical columns: **598** (79 within the same recording, 519 across recordings).
- These are repeated identical snapshots of a steady load and of zero-load standby states; they are physically plausible and were **not** deleted in Stage 1.
- Duplicate whole-recording exports: **22 pairs** (44 recordings, 7.3% of the data). Verified byte-identical at the raw-file level:
  - `l2 lenovo pentium|l2donV230.csv = l10 lenovo e430 i3|10donV230.csv`
  - `l2 lenovo pentium|l2cslV230.csv = l10 lenovo e430 i3|10cslV230.csv`
  - `l2 lenovo pentium|l2donV200.csv = l10 lenovo e430 i3|10donV200.csv`
  - `l2 lenovo pentium|l2donV210.csv = l10 lenovo e430 i3|10donV210.csv`
  - `l2 lenovo pentium|l2dslV230.csv = l10 lenovo e430 i3|10dslV230.csv`
  - `l2 lenovo pentium|l2cslV200.csv = l10 lenovo e430 i3|10cslV200.csv`
  - `l2 lenovo pentium|l2cslV210.csv = l10 lenovo e430 i3|10cslV210.csv`
  - `l2 lenovo pentium|l2dslV210.csv = l10 lenovo e430 i3|10dslV210.csv`
  - `l2 lenovo pentium|l2dslV200.csv = l10 lenovo e430 i3|10dslV200.csv`
  - `l5 dell inspiron mini|l5donV200.csv = l5 dell inspiron mini|l5conV200.csv`
  - `l5 dell inspiron mini|l5donV210.csv = l5 dell inspiron mini|l5conV210.csv`
  - `l5 dell inspiron mini|l5dslV210.csv = l5 dell inspiron mini|l5cslV210.csv`
  - `l5 dell inspiron mini|l5cslV200.csv = l5 dell inspiron mini|l5dslV200.csv`
  - `m7 zenith 18.5tft185w80ps|m7fbV200.csv = m3-zenith nu18.5 tftlcd 185w80psa|m3fbV200.csv`
  - `m7 zenith 18.5tft185w80ps|m7mbV210.csv = m3-zenith nu18.5 tftlcd 185w80psa|m3mbV210.csv`
  - `m7 zenith 18.5tft185w80ps|m7slV210.csv = m3-zenith nu18.5 tftlcd 185w80psa|m3slV210.csv`
  - `m7 zenith 18.5tft185w80ps|m7slV230.csv = m3-zenith nu18.5 tftlcd 185w80psa|m3slV230.csv`
  - `m7 zenith 18.5tft185w80ps|m7fbV210.csv = m3-zenith nu18.5 tftlcd 185w80psa|m3fbV210.csv`
  - `m7 zenith 18.5tft185w80ps|m7mbV200.csv = m3-zenith nu18.5 tftlcd 185w80psa|m3mbV200.csv`
  - `m7 zenith 18.5tft185w80ps|m7slV200.csv = m3-zenith nu18.5 tftlcd 185w80psa|m3slV200.csv`
  - `m7 zenith 18.5tft185w80ps|m7mbV230.csv = m3-zenith nu18.5 tftlcd 185w80psa|m3mbV230.csv`
  - `m7 zenith 18.5tft185w80ps|m7fbV230.csv = m3-zenith nu18.5 tftlcd 185w80psa|m3fbV230.csv`

  Laptop l10's files at all voltage conditions are copies of l2's; laptop l5's `con`/`don` and `csl`/`dsl` pairs are identical; monitor m3 and m7 share 9 identical files. These are genuine duplicate exports, not legitimate repeated measurements, and should be de-duplicated before training.

## 8. Missing values

- pldata.csv: **0 missing cells** across 14,400 × 44.
- Raw files: no empty electrical fields; the only non-numeric tokens are the `'<value> LG'` power-factor flags (3072 rows in 128 files), which pldata.csv already cleaned.

## 9. Data-quality findings

| # | Severity | Issue | Count |
|---|---|---|---|
| 1 | medium | non_numeric_power_factor_token | 3,072 rows |
| 2 | high | pldata_filename_corrupted | 26 recordings |
| 3 | high | filename_not_globally_unique | 1 filename values |
| 4 | low | duplicate_measurement_rows | 598 rows |
| 5 | high | duplicate_recording_exports | 44 recordings |
| 6 | high | pldata_row_does_not_match_raw_file | 1 recordings |
| 7 | medium | pldata_single_cell_disagreement | 2 recordings |
| 8 | info | zero_current_rows | 1,950 rows |
| 9 | medium | reactive_power_not_derivable | 11,129 rows |
| 10 | info | power_factor_definition | 775 rows |
| 11 | info | apparent_power_consistency | 168 rows |
| 12 | high | thd_column_is_not_percentage | 14,400 rows |
| 13 | high | harmonic_magnitude_implausible_scale | 13,290 rows |
| 14 | medium | irregular_sampling_interval | 9,903 intervals |
| 15 | info | short_recording_duration | 397 recordings |
| 16 | info | missing_values | 0 cells |
| 17 | info | voltage_band_labels_consistent | 14,400 rows |

Key consequences for modelling:
1. `filename` is corrupted for 26 recordings and not unique — use `(device name, filename)` as the recording key.
2. `ithd`/`vthd` are harmonic magnitudes, **not** THD percentages, and the harmonic family's absolute scale is unverified (a single harmonic can exceed the total RMS value). They may be used as relative signatures only.
3. `q` is the meter's fundamental reactive power; it is inconsistent with sqrt(S²−P²) and must be used as measured.
4. Zero-current standby rows are real, not missing; they must stay in the dataset or the classes become unbalanced.
5. Sampling is ~5 s and irregular; no interpolation to 1 s is justified.

## 10. Artifacts

- `reports/dataset_summary.md` — this report
- `reports/dataset_inventory.csv` — one row per recording (file path, device, state, duration, intervals)
- `reports/column_mapping.json` — verified column positions, units, trust levels, leakage warning
- `reports/data_quality_report.csv` — every finding with count and severity
