"""Stage 7 data acquisition - download real aggregate (whole-home) recordings.

The training data shipped with this project (`Plugload-dataset-master/`) contains
SINGLE-appliance recordings only: one device per session, 24 samples, 9.2 s apart.
A sequence-to-point CNN is trained on AGGREGATE mains windows that contain several
appliances at once, with per-appliance ground truth at every sample. That data does
not exist in this repository, so it has to be acquired.

Source (located, verified reachable, CC BY 4.0):
  iAWE - Indian Dataset for Ambient Water and Energy (official archive)
  Zenodo record 24361973, file `electricity.tar.gz`
  nominally 1 Hz, one home in New Delhi, 12 meters: mains (meters 1 and 2) plus
  sub-metered fridge, two air conditioners, washing machine, laptop, iron,
  kitchen outlets, television, water filter and water motor.

What this dataset does NOT contain: a fan channel or a lighting channel. The
VOLTIX fan + bulb objective cannot be trained from iAWE; it needs synchronized
recordings from the actual fan/bulb installation.

After extraction the 419 MB archive is removed by hand to avoid keeping both the
archive and its 1.4 GB extracted copy. `--verify` therefore needs the archive;
re-running this script downloads it again and checks the recorded SHA-256.

Usage:
    python scripts/fetch_aggregate_data.py            # download + verify + extract
    python scripts/fetch_aggregate_data.py --verify   # verify an existing archive

Nothing is invented here: this script only downloads, checksums and unpacks.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import tarfile
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "dataset" / "aggregate_fan"
ARCHIVE = DEST / "electricity.tar.gz"
URL = "https://zenodo.org/records/24361973/files/electricity.tar.gz?download=1"
SHA256 = "70fb99369a658d4817427de24dfc1be81889e49dd743f2aa08349793f45145f6"
SIZE_BYTES = 438_600_000  # ~438.6 MB, checked against the Zenodo record

# Only these members are needed; the archive holds ~3 GB of uncompressed CSVs.
NEEDED_PREFIXES = ("electricity/",)


def sha256_of(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def download(force: bool = False) -> Path:
    DEST.mkdir(parents=True, exist_ok=True)
    if ARCHIVE.exists() and not force:
        print(f"archive already present: {ARCHIVE} ({ARCHIVE.stat().st_size:,} bytes)")
        return ARCHIVE

    have = ARCHIVE.stat().st_size if ARCHIVE.exists() else 0
    headers = {"Range": f"bytes={have}-"} if have else {}
    req = urllib.request.Request(URL, headers=headers)
    mode = "ab" if have else "wb"
    print(f"downloading {URL}\n  -> {ARCHIVE} (resume at {have:,} bytes)")
    try:
        with urllib.request.urlopen(req, timeout=120) as resp, ARCHIVE.open(mode) as fh:
            total = int(resp.headers.get("Content-Length", 0)) + have
            done = have
            while True:
                block = resp.read(1 << 20)
                if not block:
                    break
                fh.write(block)
                done += len(block)
                if total:
                    pct = 100.0 * done / total
                    print(f"\r  {done/1e6:7.1f} / {total/1e6:7.1f} MB ({pct:5.1f}%)",
                          end="", flush=True)
            print()
    except (urllib.error.URLError, TimeoutError) as exc:  # pragma: no cover - network
        sys.exit(f"download failed: {exc}\nRe-run to resume from {ARCHIVE.stat().st_size:,} bytes.")
    return ARCHIVE


def verify() -> None:
    print("verifying SHA256 ...", end=" ", flush=True)
    digest = sha256_of(ARCHIVE)
    if digest != SHA256:
        sys.exit(f"MISMATCH\n  expected {SHA256}\n  actual   {digest}\n"
                 "The download is incomplete or corrupt; re-run to resume.")
    print("OK")


def extract() -> None:
    out = DEST / "iawe"
    out.mkdir(parents=True, exist_ok=True)
    print(f"extracting electricity/ members into {out}")
    with tarfile.open(ARCHIVE, "r:gz") as tf:
        members = [m for m in tf.getmembers()
                   if m.isfile() and m.name.startswith(NEEDED_PREFIXES)]
        for m in members:
            target = out / Path(m.name).name
            if target.exists() and target.stat().st_size == m.size:
                print(f"  skip {m.name} (present)")
                continue
            with tf.extractfile(m) as src, target.open("wb") as dst:  # type: ignore[union-attr]
                while True:
                    block = src.read(1 << 20)  # type: ignore[union-attr]
                    if not block:
                        break
                    dst.write(block)
            print(f"  {m.name} -> {target.name} ({m.size:,} bytes)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--verify", action="store_true", help="only verify the existing archive")
    ap.add_argument("--force", action="store_true", help="re-download from scratch")
    ap.add_argument("--no-extract", action="store_true")
    args = ap.parse_args()

    if args.verify:
        if not ARCHIVE.exists():
            sys.exit(f"{ARCHIVE.name} is not present (it is removed after extraction); "
                     "run this script without --verify to re-download it.")
        verify()
        return
    if not (ARCHIVE.exists() and ARCHIVE.stat().st_size >= SIZE_BYTES * 0.99):
        download(force=args.force)
    verify()
    if not args.no_extract:
        extract()
    print("\nThe archive may be deleted after extraction; re-run to restore it.")


if __name__ == "__main__":
    main()
