"""Download NYC TLC trip parquet files and taxi zone reference files."""

from __future__ import annotations

import argparse
import csv
import os
import re
import sys
from pathlib import Path

import pyarrow.parquet as pq
import requests

TLC_PAGE_URL = "https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page"
ALL_MONTHS = [f"{year}-{month:02d}" for year in (2024, 2025) for month in range(1, 13)]
MONTHS_2023 = [f"2023-{month:02d}" for month in range(1, 13)]
SERVICE_PREFIXES = ("yellow_tripdata_", "green_tripdata_", "fhvhv_tripdata_")
REFERENCE_FILES = ("taxi_zone_lookup.csv", "taxi_zones.zip")

TMP_DIR = Path("data/tmp")
RAW_DIR = Path("data/raw")
REF_DIR = Path("data/reference")
MANIFEST_PATH = Path("docs/data_manifest.csv")
CHUNK_SIZE = 1024 * 1024
TIMEOUT_SECONDS = 60


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Download NYC TLC Yellow, Green, HVFHV trip files and reference data."
    )
    parser.add_argument(
        "--month",
        action="append",
        dest="months",
        metavar="YYYY-MM",
        help="Target month (YYYY-MM). Repeat for multiple months; omit for all 2024-01..2025-12.",
    )
    parser.add_argument(
        "--hvfhv-2023",
        action="store_true",
        help="Download only the 12 HVFHV 2023 parquet files (2023-01..2023-12).",
    )
    args = parser.parse_args()
    if args.hvfhv_2023 and args.months:
        parser.error("Cannot combine --hvfhv-2023 with --month")
    if args.hvfhv_2023:
        args.months = list(MONTHS_2023)
    elif args.months:
        invalid = [m for m in args.months if m not in ALL_MONTHS]
        if invalid:
            parser.error(f"Month(s) must be in 2024-01..2025-12, got: {', '.join(invalid)}")
        args.months = list(dict.fromkeys(args.months))
    else:
        args.months = list(ALL_MONTHS)
    return args


def fetch_tlc_links(session: requests.Session) -> list[str]:
    """Fetch the official TLC trip record page and extract all href links."""
    try:
        resp = session.get(
            TLC_PAGE_URL,
            timeout=TIMEOUT_SECONDS,
            headers={"User-Agent": "Mozilla/5.0"},
        )
        resp.raise_for_status()
    except requests.RequestException as exc:
        print(f"ERROR: Failed to read TLC page ({TLC_PAGE_URL}): {exc}", file=sys.stderr)
        sys.exit(1)

    return [u.strip() for u in re.findall(r"""href=['"]([^'"]+)['"]""", resp.text)]


def resolve_targets(
    links: list[str],
    months: list[str],
    prefixes: tuple[str, ...] = SERVICE_PREFIXES,
    include_reference: bool = True,
) -> list[tuple[str, Path]]:
    """Resolve exact download URLs and destination paths from scraped TLC links."""
    targets: list[tuple[str, Path]] = []

    if include_reference:
        for ref_name in REFERENCE_FILES:
            hits = sorted(set(u for u in links if u.endswith(f"/{ref_name}")))
            if len(hits) != 1:
                print(
                    f"ERROR: Expected 1 link for reference file '{ref_name}', found {len(hits)}: {hits}",
                    file=sys.stderr,
                )
                sys.exit(1)
            targets.append((hits[0], REF_DIR / ref_name))

    for month in months:
        for prefix in prefixes:
            filename = f"{prefix}{month}.parquet"
            hits = sorted(set(u for u in links if u.endswith(f"/{filename}")))
            if len(hits) != 1:
                print(
                    f"ERROR: Expected 1 link for trip file '{filename}', found {len(hits)}: {hits}",
                    file=sys.stderr,
                )
                sys.exit(1)
            targets.append((hits[0], RAW_DIR / filename))

    return targets


def get_content_length(session: requests.Session, url: str) -> int:
    """Query server HEAD headers (uncompressed) to obtain exact Content-Length."""
    try:
        resp = session.head(
            url,
            timeout=TIMEOUT_SECONDS,
            allow_redirects=True,
            headers={"Accept-Encoding": "identity", "User-Agent": "Mozilla/5.0"},
        )
        resp.raise_for_status()
    except requests.RequestException as exc:
        print(f"ERROR: HEAD request failed for {url}: {exc}", file=sys.stderr)
        sys.exit(1)

    raw_length = resp.headers.get("Content-Length")
    if not raw_length or not raw_length.isdigit():
        print(f"ERROR: Missing or invalid Content-Length header for {url}: {raw_length!r}", file=sys.stderr)
        sys.exit(1)
    return int(raw_length)


def format_bytes(num_bytes: int) -> str:
    """Format byte count as human-readable MiB/GiB alongside exact bytes."""
    if num_bytes >= 1024 ** 3:
        return f"{num_bytes:,} bytes ({num_bytes / (1024 ** 3):.2f} GiB)"
    return f"{num_bytes:,} bytes ({num_bytes / (1024 ** 2):.2f} MiB)"


def download_file(session: requests.Session, url: str, dest: Path, expected_bytes: int) -> None:
    """Download URL to data/tmp, verify exact Content-Length, and move to destination."""
    tmp_path = TMP_DIR / dest.name
    if tmp_path.exists():
        tmp_path.unlink()

    downloaded = 0
    try:
        with session.get(
            url,
            stream=True,
            timeout=TIMEOUT_SECONDS,
            headers={"Accept-Encoding": "identity", "User-Agent": "Mozilla/5.0"},
        ) as resp:
            resp.raise_for_status()
            with tmp_path.open("wb") as fh:
                for chunk in resp.iter_content(chunk_size=CHUNK_SIZE):
                    if chunk:
                        fh.write(chunk)
                        downloaded += len(chunk)
    except requests.RequestException as exc:
        if tmp_path.exists():
            tmp_path.unlink()
        print(f"ERROR: Download failed for {dest.as_posix()} ({url}): {exc}", file=sys.stderr)
        sys.exit(1)

    if downloaded != expected_bytes:
        if tmp_path.exists():
            tmp_path.unlink()
        print(
            f"ERROR: Size mismatch for {dest.as_posix()}: downloaded {downloaded} bytes, "
            f"expected {expected_bytes} bytes",
            file=sys.stderr,
        )
        sys.exit(1)

    dest.parent.mkdir(parents=True, exist_ok=True)
    os.replace(tmp_path, dest)


def read_parquet_rows(path: Path) -> int:
    """Read row count from parquet footer metadata without loading trip rows."""
    return pq.read_metadata(path).num_rows


def update_manifest(records: list[dict[str, str]]) -> None:
    """Write docs/data_manifest.csv preserving any existing rows for other files."""
    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    merged: dict[str, dict[str, str]] = {}

    if MANIFEST_PATH.exists():
        with MANIFEST_PATH.open("r", newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                if row.get("file"):
                    merged[row["file"]] = row

    for rec in records:
        merged[rec["file"]] = rec

    fieldnames = ["file", "url", "bytes", "rows"]
    with MANIFEST_PATH.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for key in sorted(merged):
            writer.writerow(merged[key])


def main() -> None:
    """Inspect server sizes, download missing/incomplete TLC files, and write manifest."""
    args = parse_args()
    for directory in (TMP_DIR, RAW_DIR, REF_DIR, MANIFEST_PATH.parent):
        directory.mkdir(parents=True, exist_ok=True)

    session = requests.Session()
    links = fetch_tlc_links(session)
    if args.hvfhv_2023:
        targets = resolve_targets(
            links,
            args.months,
            prefixes=("fhvhv_tripdata_",),
            include_reference=False,
        )
    else:
        targets = resolve_targets(links, args.months)

    plan: list[tuple[str, Path, int, bool]] = []
    total_bytes = 0
    remaining_bytes = 0

    for url, dest in targets:
        expected = get_content_length(session, url)
        already_complete = dest.exists() and dest.stat().st_size == expected
        total_bytes += expected
        if not already_complete:
            remaining_bytes += expected
        plan.append((url, dest, expected, already_complete))

    print(f"Target files: {len(plan)} (months: {', '.join(args.months)})")
    print(f"Total size from server headers: {format_bytes(total_bytes)}")
    print(f"Remaining to download: {format_bytes(remaining_bytes)}")

    manifest_records: list[dict[str, str]] = []
    for url, dest, expected, already_complete in plan:
        rel_file = dest.as_posix()
        if already_complete:
            print(f"[SKIP] {rel_file} ({expected:,} bytes already complete)")
        else:
            print(f"[GET ] {rel_file} ({expected:,} bytes)...")
            download_file(session, url, dest, expected)
            print(f"[OK  ] {rel_file} ({expected:,} bytes)")

        rows_str = str(read_parquet_rows(dest)) if dest.suffix == ".parquet" else ""
        manifest_records.append(
            {
                "file": rel_file,
                "url": url,
                "bytes": str(expected),
                "rows": rows_str,
            }
        )

    update_manifest(manifest_records)
    print(f"Manifest written: {MANIFEST_PATH.as_posix()} ({len(manifest_records)} files processed)")


if __name__ == "__main__":
    main()
