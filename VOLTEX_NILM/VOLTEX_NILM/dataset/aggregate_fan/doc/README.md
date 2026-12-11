# iAWE: Indian Dataset for Ambient Water and Energy

Measurements from the 2013 iAWE deployment in one home in New Delhi. The original paper documents a 73-day multimodal deployment; do not infer that every sensor has this coverage. This archive accompanies the original paper and includes the cleared research data and documentation. Consult the release manifest for exact coverage, formats, provenance, and any privacy-related exclusions.

## Files and use

| File | Description | Data rows |
|---|---|---:|
| `electricity.tar.gz` | Original electricity CSV archive, 12 meters and meter-to-appliance labels | Varies by meter |
| `iawe.h5` | Historical NILMTK electricity representation, 12 meter tables | Varies by meter |
| `light_temp.csv.gz` | Ambient light and temperature, legacy CSV source | 4,310,173 |
| `light_temp-sql-derived.csv.gz` | Same fields exported from legacy SQL; alternative source | 4,310,173 |
| `pir.csv.gz` | PIR motion records | 966,798 |
| `water_meter.csv.gz` | Water meter pulse-state records, legacy CSV source | 32,250,081 |
| `water-sql-derived.csv.gz` | Same fields exported from legacy SQL; alternative source | 32,250,081 |
| `sys_info.csv.gz` | Acquisition diagnostics, with device IDs/types replaced by stable pseudonyms | 2,671,802 |
| `ct_data_controlled.csv` | Original controlled-event trace; see annotation notes on NUL bytes | 29,455 lines |
| `iawe-annotation-companions.tar.gz` | Four original companion streams for the annotated subset | See data dictionary |

The two ambient versions and the two water versions have equal row counts,
but their ordered records were not verified equal. Treat them as alternatives,
not as additional observations to concatenate. PIR and system diagnostics
matched across their respective normalized legacy sources and are included
once. The SQL exports were converted to CSV without executing the dumps;
database headers and session commands are not included. The original
electricity archives retain their original format and bytes. The HDF5 is a
derived legacy representation and its row counts differ from the raw CSVs.

- `SHA256SUMS`: checksums for all ten data files.
- `DATA-DICTIONARY.md`: file layouts, timestamp interpretation, known units and omissions.
- [NILMTK channel metadata](https://github.com/nilmtk/nilmtk/tree/master/nilmtk/dataset_converters/iawe/metadata) and [legacy converter](https://github.com/nilmtk/nilmtk/blob/master/nilmtk/dataset_converters/iawe/convert_iawe.py).

For whole-home active power, align and sum mains meters 1 and 2. If one channel is missing, the sum is not a valid observed whole-home measurement. The author's [recommended comparison window](https://github.com/nilmtk/nilmtk/issues/756) is July 13 to August 4, 2013. The documented NILMTK converter interprets Unix timestamps as UTC and displays them as Asia/Kolkata. Its current code resamples to one-minute means and fills missing power with zeros; this can obscure the distinction between missing observations and true zero load. The recovered legacy HDF5 is not assumed to be the output of this exact converter revision. For outage-sensitive work, use the raw timestamps, track gaps explicitly, and report the missing-data treatment and evaluated interval. Verify actual archive behavior before assuming the published HDF5 follows this exact converter revision.

See `QUICKSTART.md` for getting started, validation, and common questions.

Public supporting material:
- [Original deployment repository](https://github.com/nipunbatra/Home_Deployment)
- [Appliance metadata and deployment notes](https://github.com/nipunbatra/Home_Deployment/wiki/Appliance-Metadata)
- [Original author FAQ: sensor units, timestamps, and known issues](https://gist.github.com/nipunbatra/52ac6e5ba32e7260c4e9)
- [Original electrical and multimodal annotations](https://github.com/nipunbatra/Home_Deployment/blob/master/dataset/Readme.md)
- [Official iAWE project page](https://iawe.github.io/)

## Citation and rights

Cite both the [original BuildSys paper](https://doi.org/10.1145/2528282.2528293) and the [version-specific DOI of this dataset](https://doi.org/10.5281/zenodo.24361973). If you use the NILMTK software, cite [the NILMTK paper](https://doi.org/10.1145/2602044.2602051) as well. See `CITATIONS.bib`. The files in this dataset release are provided under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Linked software and the original paper have separate terms.
