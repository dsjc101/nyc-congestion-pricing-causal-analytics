"""Reconcile raw manifest row counts against dbt staging views and write docs/data_quality.md."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path
import sys

import duckdb

DB_PATH = Path("data/warehouse/nyc.duckdb")
MANIFEST_PATH = Path("docs/data_manifest.csv")
REPORT_PATH = Path("docs/data_quality.md")

ALL_MONTHS = [f"{year}-{month:02d}" for year in (2024, 2025) for month in range(1, 13)]
DEV_MONTHS = ["2024-01", "2025-01"]

SERVICE_PICKUP_COLS = {
    "yellow": "tpep_pickup_datetime",
    "green": "lpep_pickup_datetime",
    "fhvhv": "pickup_datetime",
}


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Reconcile raw TLC row counts with stg_trips and write docs/data_quality.md."
    )
    parser.add_argument(
        "--dev-mode",
        action="store_true",
        help="Reconcile only dev_mode months (2024-01 and 2025-01) instead of all 24 months.",
    )
    return parser.parse_args()


def load_manifest_rows() -> dict[str, int]:
    """Read raw row counts from docs/data_manifest.csv keyed by relative file path."""
    if not MANIFEST_PATH.exists():
        print(f"ERROR: Missing {MANIFEST_PATH.as_posix()}", file=sys.stderr)
        sys.exit(1)
    manifest: dict[str, int] = {}
    with MANIFEST_PATH.open("r", newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            f = row.get("file", "")
            r = row.get("rows", "")
            if f.startswith("data/raw/") and r:
                manifest[f] = int(r)
    return manifest


def main() -> None:
    """Reconcile raw, removed, kept, and quality flag counts per service and month."""
    args = parse_args()
    months = DEV_MONTHS if args.dev_mode else ALL_MONTHS

    if not DB_PATH.exists():
        print(f"ERROR: Missing warehouse database {DB_PATH.as_posix()}. Run dbt first.", file=sys.stderr)
        sys.exit(1)

    manifest = load_manifest_rows()
    con = duckdb.connect(str(DB_PATH), read_only=True)

    # Query kept rows and quality flags directly from dbt's stg_trips view
    stg_rows = con.execute(
        """
        SELECT
            service,
            file_month,
            COUNT(*) AS kept_rows,
            COUNT(*) FILTER (WHERE flag_bad_duration) AS bad_duration_rows,
            COUNT(*) FILTER (WHERE flag_bad_distance) AS bad_distance_rows,
            COUNT(*) FILTER (WHERE flag_negative_fare) AS negative_fare_rows
        FROM stg_trips
        GROUP BY service, file_month
        """
    ).fetchall()

    stg_by_key = {
        (svc, fm): {
            "kept": int(kept),
            "flag_bad_duration": int(dur),
            "flag_bad_distance": int(dist),
            "flag_negative_fare": int(neg),
        }
        for svc, fm, kept, dur, dist, neg in stg_rows
    }

    expected_keys = {(svc, m) for svc in SERVICE_PICKUP_COLS for m in months}
    if set(stg_by_key.keys()) != expected_keys:
        print(
            f"ERROR: stg_trips keys mismatch. Expected {len(expected_keys)} (service, month) pairs, "
            f"found {len(stg_by_key)}. Missing: {sorted(expected_keys - set(stg_by_key))}, "
            f"Extra: {sorted(set(stg_by_key) - expected_keys)}",
            file=sys.stderr,
        )
        sys.exit(1)

    records: list[dict[str, object]] = []
    for service, pickup_col in SERVICE_PICKUP_COLS.items():
        for month in months:
            raw_file = f"data/raw/{service}_tripdata_{month}.parquet"
            if raw_file not in manifest:
                print(f"ERROR: {raw_file} missing from {MANIFEST_PATH.as_posix()}", file=sys.stderr)
                sys.exit(1)
            raw_rows = manifest[raw_file]

            raw_check, removed_oom, removed_null_zone = con.execute(
                f"""
                SELECT
                    COUNT(*) AS raw_count,
                    COUNT(*) FILTER (
                        WHERE {pickup_col} IS NULL
                           OR strftime({pickup_col}, '%Y-%m') != '{month}'
                    ) AS removed_out_of_month,
                    COUNT(*) FILTER (
                        WHERE {pickup_col} IS NOT NULL
                          AND strftime({pickup_col}, '%Y-%m') = '{month}'
                          AND (PULocationID IS NULL OR DOLocationID IS NULL)
                    ) AS removed_null_zone
                FROM read_parquet('{raw_file}')
                """
            ).fetchone()

            if int(raw_check) != raw_rows:
                print(
                    f"ERROR: Manifest mismatch for {raw_file}: manifest={raw_rows}, parquet={raw_check}",
                    file=sys.stderr,
                )
                sys.exit(1)

            removed_oom_i = int(removed_oom)
            removed_nz_i = int(removed_null_zone)
            removed_total = removed_oom_i + removed_nz_i
            stg = stg_by_key[(service, month)]
            kept = stg["kept"]

            if raw_rows != removed_total + kept:
                print(
                    f"ERROR: Reconciliation failed for {raw_file}: raw={raw_rows} != "
                    f"removed({removed_total}) + kept({kept}) = {removed_total + kept}",
                    file=sys.stderr,
                )
                sys.exit(1)

            records.append(
                {
                    "service": service,
                    "month": month,
                    "raw": raw_rows,
                    "removed_oom": removed_oom_i,
                    "removed_null_zone": removed_nz_i,
                    "removed_total": removed_total,
                    "kept": kept,
                    "flag_bad_duration": stg["flag_bad_duration"],
                    "flag_bad_distance": stg["flag_bad_distance"],
                    "flag_negative_fare": stg["flag_negative_fare"],
                }
            )

    scope_label = "dev_mode (2024-01 and 2025-01)" if args.dev_mode else "full window (2024-01 to 2025-12)"
    lines = [
        "# Staging Data Quality & Reconciliation Report",
        "",
        f"Scope: **{scope_label}** ({len(records)} files reconciled against `docs/data_manifest.csv` and `stg_trips`).",
        "",
        "Rules:",
        "- **Removed — Out-of-month pickup:** `pickup_at IS NULL` or `strftime(pickup_at, '%Y-%m') != file_month`",
        "- **Removed — Null zone:** `pu_zone_id IS NULL` or `do_zone_id IS NULL` (among in-month pickups)",
        "- **Flagged only (kept):** `flag_bad_duration` (`<= 0` or `> 21,600` seconds), `flag_bad_distance` (`< 0` or `> 200` miles), `flag_negative_fare` (`base_fare < 0`)",
        "",
        "## Service Totals",
        "",
        "| Service | Files | Raw Rows | Removed: Out-of-Month | Removed: Null Zone | Removed Total | Kept Rows | `flag_bad_duration` | `flag_bad_distance` | `flag_negative_fare` |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]

    print(f"=== DATA QUALITY SUMMARY ({scope_label}) ===")
    for service in SERVICE_PICKUP_COLS:
        svc_recs = [r for r in records if r["service"] == service]
        s_raw = sum(int(r["raw"]) for r in svc_recs)
        s_oom = sum(int(r["removed_oom"]) for r in svc_recs)
        s_nz = sum(int(r["removed_null_zone"]) for r in svc_recs)
        s_rem = sum(int(r["removed_total"]) for r in svc_recs)
        s_kept = sum(int(r["kept"]) for r in svc_recs)
        s_dur = sum(int(r["flag_bad_duration"]) for r in svc_recs)
        s_dist = sum(int(r["flag_bad_distance"]) for r in svc_recs)
        s_neg = sum(int(r["flag_negative_fare"]) for r in svc_recs)
        lines.append(
            f"| `{service}` | {len(svc_recs)} | {s_raw:,} | {s_oom:,} | {s_nz:,} | {s_rem:,} | {s_kept:,} | "
            f"{s_dur:,} | {s_dist:,} | {s_neg:,} |"
        )
        print(
            f"{service}: files={len(svc_recs)}, raw={s_raw:,}, removed={s_rem:,} "
            f"(oom={s_oom:,}, null_zone={s_nz:,}), kept={s_kept:,}, "
            f"flags=(dur={s_dur:,}, dist={s_dist:,}, neg_fare={s_neg:,})"
        )

    lines.extend(["", "## Per-Service, Per-Month Reconciliation", ""])
    for service in SERVICE_PICKUP_COLS:
        lines.append(f"### {service}")
        lines.append("")
        lines.append(
            "| Month | Raw Rows | Removed: Out-of-Month | Removed: Null Zone | Removed Total | Kept Rows | `flag_bad_duration` | `flag_bad_distance` | `flag_negative_fare` |"
        )
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
        for r in [rec for rec in records if rec["service"] == service]:
            lines.append(
                f"| `{r['month']}` | {r['raw']:,} | {r['removed_oom']:,} | {r['removed_null_zone']:,} | "
                f"{r['removed_total']:,} | {r['kept']:,} | {r['flag_bad_duration']:,} | "
                f"{r['flag_bad_distance']:,} | {r['flag_negative_fare']:,} |"
            )
        lines.append("")

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"Reconciliation passed for all {len(records)} file(s). Wrote {REPORT_PATH.as_posix()}")


if __name__ == "__main__":
    main()
