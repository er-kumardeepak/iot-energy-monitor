# iAWE data dictionary

The measurement streams come from one home in New Delhi. The original paper
describes a 73-day multimodal deployment, not a uniform observation window
for all sensors. For example, the raw electricity mains have observations from
May 24 through August 5, 2013 UTC, but two air-conditioner streams extend into
September. Coverage and missingness are stream-specific.

## Electricity

| Field | Interpretation |
|---|---|
| timestamp | Unix seconds; UTC instant; convert to Asia/Kolkata for local time |
| W | Active power in watts |
| VAR | Reactive power in var |
| VA | Apparent power in volt-amperes |
| f | Frequency in hertz |
| V or VLN | Voltage in volts (VLN denotes line-to-neutral) |
| PF | Power factor, dimensionless |
| A | Electric current in amperes |

Meters 1 and 2 have `timestamp,W,VAR,VA,f,VLN,PF,A`. Meters 3 to 11 use
`V` instead of `VLN`. Meter 12 has only `timestamp,W`. Within
`electricity.tar.gz`, `electricity/labels.dat` maps the 12 meter numbers to
the measured appliances and mains. These are not the appliance inventory IDs
in the separate deployment documentation. The original archive has duplicate
and missing timestamps; take explicit steps to deduplicate and align the
two mains before comparing with appliance loads.

`iawe.h5` contains the legacy 12-meter electricity representation. It is not
the output of a newly run converter and differs in row counts from the raw
files. It is also distinct from the one-minute, equal-length, water-motor-free
HDF5 described in the author's historical FAQ; do not use those legacy
preprocessing claims for this recovered file. See [NILMTK iAWE channel metadata](https://github.com/nilmtk/nilmtk/tree/master/nilmtk/dataset_converters/iawe/metadata).
The author's [recommended comparison window](https://github.com/nilmtk/nilmtk/issues/756)
is July 13 through August 4, 2013; document your actual time bounds, whether
endpoints are inclusive, and missing-value handling.

## Ambient and water

| File(s) | Columns |
|---|---|
| light_temp.csv.gz, light_temp-sql-derived.csv.gz | timestamp, node_id, light, temp |
| pir.csv.gz | timestamp, node_id |
| water_meter.csv.gz, water-sql-derived.csv.gz | meter_id, timestamp, state |

The [original author FAQ](https://gist.github.com/nipunbatra/52ac6e5ba32e7260c4e9)
documents ambient timestamps as Unix epochs, light on a 0–100 scale, and
temperature in Fahrenheit. A PIR row denotes a motion detection at that node,
not continuous occupancy. Sampling is irregular. Some legacy ambient/PIR
timestamps are negative; the author recommends ignoring them. For analyses,
filter to plausible deployment dates before converting or synchronizing
timestamps. The archive preserves the original values.

The water
measurements are pulse states, not a ready-made volume or flow series. The
historical FAQ identifies the first column as the meter and third as an event
indicator intended to be 0/1. The raw legacy export does not always conform:
there are implausible timestamp/indicator combinations. Validate column
contents before use rather than silently correcting or treating every row as
an event. The author also notes false repeated readings close together due
to acquisition noise and polling. Do not infer volume without validated
timing and calibration. The two sources for ambient
light/temperature and for water are alternatives: equal counts alone do not
establish equal events. Do not merge them or silently pick one without recording
your source.

### Verified coverage and quality

Timestamps are Unix seconds: ambient/PIR and diagnostics use whole seconds;
water can include fractional seconds. Parse as UTC, then convert to
Asia/Kolkata for display. Do not manually add 5:30 before parsing. The water
logger used local time in filenames, not in the epoch values. The controlled
annotation table uses local clock times as described below.

The following bounds use only dates in calendar year 2013. Other values
remain preserved in the archived CSVs. Source variant files derived from SQL
were not used to calculate these bounds.

| File / time field | 2013 UTC range | Rows outside 2013 |
|---|---|---:|
| light_temp / timestamp | May 24 09:30:45 to Aug 5 15:23:09 | 113,598 |
| pir / timestamp | May 24 09:29:59 to Aug 5 15:22:58 | 25,274 |
| water_meter / timestamp | May 30 08:38:32.82 to Aug 2 07:29:59.89 | 19 |
| sys_info / client_time | Jun 3 09:20:54 to Aug 5 16:31:57 | 11,082 |
| sys_info / server_time | Jun 3 09:20:54 to Aug 5 16:31:57 | 0 |

The scanned water CSV also contains 22 nonbinary states. A valid timestamp
still does not guarantee a valid pulse; review closely spaced transitions
and document any debouncing or filtering. Light is on the device's 0–100
scale; it is not documented here in lux.

## Controlled-event annotations and calibration

The [original repository](https://github.com/nipunbatra/Home_Deployment/blob/master/dataset/Readme.md)
documents controlled electrical events and available multimodal annotations.
The [controlled-event trace](https://github.com/nipunbatra/Home_Deployment/blob/master/dataset/ct_data_controlled.csv)
is a separate legacy file, not another time interval from the 12-meter archive.
The original trace contains NUL bytes; readers may need to discard those
bytes in a copy before CSV parsing. Keep the original unchanged for verification.
The README lists 101 controlled electrical events on August 4, 2013, in IST;
that annotation clock is different from the Unix seconds in sensor CSV files.

The companion archive includes byte-preserved `light_temp.csv` (144,821
records), `pir.csv` (32,668), `smart_meter.csv` (102,403 and one blank
record), and `water.csv` (three records), sourced from the public dataset
folder. They are separate from the larger measurement exports. The smart
meter file retains a duplicated `FwdVARh` header; rename it explicitly if your
reader requires unique columns. The separate jPlug companion is not included
because its device-ID column contains device identifiers. Appliance-level
measurements in the primary electricity archive remain included.

The paper describes an 18-fixture annotation/measurement exercise. A complete
separate fixture-level calibration table has not been verified among the recovered
public artifacts. The water pulses in this release are not fixture labels.
See the original FAQ for the authors' discussion of that limitation, and the
[appliance metadata](https://github.com/nipunbatra/Home_Deployment/wiki/Appliance-Metadata)
for the published inventory.

## Diagnostics

`sys_info.csv.gz` has `cpu_usage,mem_free,disk_free,client_time,client_type,client_id,server_time,avg_ping,packet_loss`.
Client IDs and client types are stable pseudonyms within this file. The two
time columns are kept separately; do not assume synchronized clocks.
The [logger](https://github.com/nipunbatra/Home_Deployment/blob/master/software/sensors_sbc/sysinfo.py)
reports CPU percent, available memory in decimal MB, and average ping
round-trip time in milliseconds. Despite its name, `disk_free` is populated
with disk usage percent in that code. Treat `packet_loss` cautiously because
the legacy logger can leave its default rather than parse the real value.
The purpose of the file is to inspect acquisition conditions and missingness.
It excludes database host/version metadata, SQL commands and the original
client identifier mapping.

For instrumentation and data collection methods, see the
[original paper](https://doi.org/10.1145/2528282.2528293) and
[deployment repository](https://github.com/nipunbatra/Home_Deployment).
