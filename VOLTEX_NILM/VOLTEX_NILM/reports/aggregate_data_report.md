# Stage 7 aggregate data report

Source: **iAWE** - Indian Dataset for Ambient Water and Energy, official archive
(Zenodo record 24361973, `electricity.tar.gz`, CC BY 4.0). One home in New Delhi,
1 Hz, 12 meters. Downloaded and checksum-verified by `scripts/fetch_aggregate_data.py`.

## Meter inventory (measured, from `labels.dat`)

| meter | label | samples | mean W | max W | first timestamp | last timestamp |
|---:|---|---:|---:|---:|---|---|
| 1 | mains | 4,391,039 | 218.8 | 4233.2 | 2013-05-24 00:00 | 2013-08-05 15:33 |
| 2 | mains | 4,391,011 | 605.9 | 6390.9 | 2013-05-24 00:00 | 2013-08-05 15:33 |
| 3 | fridge | 4,538,844 | 59.5 | 879.3 | 2013-06-07 00:00 | 2013-08-05 16:32 |
| 4 | air conditioner | 640,250 | 1077.2 | 2060.3 | 2013-06-07 15:04 | 2013-09-18 03:10 |
| 5 | air conditioner | 516,704 | 1256.4 | 5207.1 | 2013-06-07 15:05 | 2013-09-13 13:10 |
| 6 | washing machine | 23,740 | 204.3 | 574.1 | 2013-06-10 01:32 | 2013-08-04 06:59 |
| 7 | laptop computer | 2,550,997 | 33.4 | 113.3 | 2013-06-07 01:04 | 2013-08-05 16:32 |
| 8 | iron | 7,134 | 365.3 | 1289.6 | 2013-06-07 09:37 | 2013-08-04 06:54 |
| 9 | kitchen outlets | 13,340 | 60.1 | 1390.6 | 2013-06-24 04:36 | 2013-08-04 09:22 |
| 10 | television | 428,937 | 73.6 | 79.6 | 2013-06-12 06:26 | 2013-08-05 13:39 |
| 11 | water filter | 1,694,622 | 0.8 | 57.2 | 2013-07-12 09:38 | 2013-08-05 16:32 |
| 12 | water motor | 447,812 | 1.6 | 32767.0 | 2013-05-30 07:21 | 2013-07-05 10:11 |

## Aligned table
- output: `dataset\aggregate_fan\iawe_1hz.csv.gz`
- rows: 4,374,632 observed 1 s samples
- **correction:** this is not a continuous 1 s recording. 23.1 % of consecutive
  samples are 2-5 s apart (the mains meters drop seconds), so a "strict 1 s grid"
  claim would be false. See `reports/nilm_data_quality.md` for the audited
  spacing counts and the 10 s block resampling used for modelling.
- span: 2013-05-24 00:00:00+00:00 -> 2013-08-05 15:33:15+00:00
- continuous runs kept: 100 (dropped 21 shorter than 0.5 h)
- coverage of the wall-clock span: 68.7 %
- whole-home power: meter 1 + meter 2

## Sub-metered channels
| column | observations | mean W | on-fraction (>=10 W) | max W |
|---|---:|---:|---:|---:|
| fridge_w | 3,138,991 (71.8 %) | 58.9 | 45.6 % | 863.0 |
| air_conditioner_w | 280,073 (6.4 %) | 1609.3 | 6.4 % | 2060.3 |
| air_conditioner_m5_w | 331,943 (7.6 %) | 1300.4 | 7.6 % | 5207.1 |
| washing_machine_w | 17,273 (0.4 %) | 203.4 | 0.4 % | 574.1 |
| laptop_computer_w | 1,751,353 (40.0 %) | 33.5 | 35.6 % | 113.3 |
| iron_w | 5,188 (0.1 %) | 338.8 | 0.0 % | 1289.6 |
| kitchen_outlets_w | 10,806 (0.2 %) | 52.5 | 0.0 % | 1383.5 |
| television_w | 299,669 (6.9 %) | 73.6 | 6.8 % | 79.6 |
| water_filter_w | 1,152,195 (26.3 %) | 0.8 | 0.2 % | 57.2 |
| water_motor_w | 318,592 (7.3 %) | 1.6 | 0.0 % | 32767.0 (sensor sentinel; 32513 W also present) |

## Findings that constrain Stage 7
- **No fan channel and no lighting channel exist in this archive.** `labels.dat` meters
  `mains`, `fridge`, `air conditioner` (x2), `washing machine`, `laptop computer`, `iron`,
  `kitchen outlets`, `television`, `water filter`, `water motor`.
- So the CNN is trained and validated here on the real aggregate signals this source
  does provide. The fan + bulb objective still requires recordings of the VOLTIX
  fan/bulb installation - see `scripts/collect_load_data.py`.
- Appliance columns are NaN outside their metered coverage; they are never zero-filled,
  because a missing meter is not a switched-off appliance.
- `water_motor_w` sentinel values above 10 kW are converted to NaN in
  `dataset/processed/nilm_10s.csv.gz`; they are sensor faults, not motor load.
- fan_count (0-7) and bulb_count (0-5) stay untrainable: no public or project source
  records per-fixture counts. They are reported missing, not invented.
