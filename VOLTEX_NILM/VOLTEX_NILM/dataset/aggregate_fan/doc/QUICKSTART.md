# Start using iAWE

1. Download the modalities you need from the official dataset record. Keep the
   original filenames. Verify the downloads with `sha256sum -c SHA256SUMS`
   (or `shasum -a 256 -c SHA256SUMS` on macOS). For a subset, compare the hash
   of each downloaded file with its manifest entry.
2. List members of any tar file with `tar -tzf FILE.tar.gz`. Extract into a
   new directory. SQL exports are data, not an application installer. Prefer
   release CSV exports if available; do not run unreviewed dump statements
   against a live database.
3. For NILM, use `electricity.tar.gz` for original CSVs or `iawe.h5` for
   legacy compatibility. In the raw archive, `electricity/labels.dat`
   maps channels to appliances; `1.csv` and `2.csv` are the two mains.
   `W` is active power in watts. Timestamps are Unix seconds; convert from
   UTC to Asia/Kolkata if you need local time. Read only needed columns and
   resample explicitly before comparing channels.
4. Start from July 13 to August 4, 2013 for NILM comparisons. Report your
   actual dates, sampling, aggregation, and gap rules. Keep missing readings
   as missing unless you have a reason to impute; gaps and outages are not
   interchangeable. Use an inner alignment or other explicit common support
   before summing the mains. Different appliances cover different intervals.
5. Cite the 2013 paper for methods and original collection and the **versioned**
   dataset DOI for the files you used. Cite the NILMTK paper separately if you
   use the toolkit.

## Example: align the two mains by one-minute intervals

After extracting the electricity archive:

```python
import pandas as pd

def load_mains(path):
    frame = pd.read_csv(path, usecols=["timestamp", "W"], na_values=[r"\N"])
    frame["time"] = pd.to_datetime(frame["timestamp"], unit="s", utc=True)
    frame = frame.drop_duplicates("time").set_index("time").sort_index()
    return frame["W"].resample("1min").mean()

mains = pd.concat(
    [load_mains("electricity/1.csv"), load_mains("electricity/2.csv")],
    axis=1,
)
mains.columns = ["mains_1_w", "mains_2_w"]
mains["total_active_w"] = mains.sum(axis=1, min_count=2)
# Keep NaN when either mains stream has no observation in the interval.
```

The legacy HDF5 has tables at `/building1/elec/meter1` through
`/building1/elec/meter12`. Use PyTables to inspect the structure; confirm your
reader's compatibility with the legacy HDF5 before processing. The recovered
file and CSV archive differ slightly in row counts and are not identical
representations. Do not apply assumptions from the current converter to the
historical file without checking.
