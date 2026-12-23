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

MONTHS_2024_2025 = [f"{year}-{month:02d}" for year in (2024, 2025) for month in range(1, 13)]
MONTHS_2023_2025 = [f"{year}-{month:02d}" for year in (2023, 2024, 2025) for month in range(1, 13)]
DEV_MONTHS = ["2024-01", "2025-01"]

SERVICE_MONTHS = {
    "yellow": MONTHS_2024_2025,
    "green": MONTHS_2024_2025,
    "fhvhv": MONTHS_2023_2025,
}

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
    service_months = {
        svc: (DEV_MONTHS if args.dev_mode else SERVICE_MONTHS[svc])
        for svc in SERVICE_PICKUP_COLS
    }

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

    expected_keys = {(svc, m) for svc, ms in service_months.items() for m in ms}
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
        for month in service_months[service]:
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

    scope_label = "dev_mode (2024-01 and 2025-01)" if args.dev_mode else "full window (2024-01 to 2025-12; HVFHV 2023-01 to 2025-12)"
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

    mart_exists = con.execute(
        """
        SELECT COUNT(*)
        FROM information_schema.tables
        WHERE table_schema = 'main'
          AND table_name IN ('mart_zone_hour', 'int_yellow_twins')
        """
    ).fetchone()[0] == 2

    if mart_exists:
        mart_rows = con.execute(
            """
            SELECT
                service,
                strftime(pickup_date, '%Y-%m') AS month,
                SUM(trips_main) AS trips_main,
                SUM(trips_strict) AS trips_strict,
                SUM(money_trips) AS money_trips,
                SUM(fee_trips) AS fee_trips
            FROM mart_zone_hour
            GROUP BY 1, 2
            """
        ).fetchall()
        twin_rows = con.execute(
            """
            SELECT
                neg_file_month AS month,
                COUNT(*) AS removed_neg_twins
            FROM int_yellow_twins
            GROUP BY 1
            """
        ).fetchall()

        mart_by_key = {
            (svc, m): {
                "trips_main": int(tm),
                "trips_strict": int(ts),
                "money_trips": int(mt),
                "fee_trips": int(ft) if ft is not None else None,
            }
            for svc, m, tm, ts, mt, ft in mart_rows
        }
        twins_by_month = {m: int(cnt) for m, cnt in twin_rows}

        for r in records:
            key = (str(r["service"]), str(r["month"]))
            if key not in mart_by_key:
                print(f"ERROR: Missing {key} in mart_zone_hour", file=sys.stderr)
                sys.exit(1)
            mdata = mart_by_key[key]
            neg_twins = twins_by_month.get(str(r["month"]), 0) if r["service"] == "yellow" else 0
            if mdata["trips_main"] + neg_twins != int(r["kept"]):
                print(
                    f"ERROR: Mart reconciliation failed for {key}: "
                    f"trips_main({mdata['trips_main']}) + neg_twins({neg_twins}) != kept({r['kept']})",
                    file=sys.stderr,
                )
                sys.exit(1)
            r["trips_main"] = mdata["trips_main"]
            r["neg_twins"] = neg_twins
            r["trips_strict"] = mdata["trips_strict"]
            r["money_trips"] = mdata["money_trips"]
            r["fee_trips"] = mdata["fee_trips"]

        lines.extend(
            [
                "## Mart Counting Rules (`mart_zone_hour` & `int_yellow_twins`)",
                "",
                "- **`int_yellow_twins`:** One-to-one pairing of Yellow negative `base_fare` rows (`< 0`) with positive rows (`> 0`) sharing identical `vendor_id`, `pickup_at`, `dropoff_at`, `pu_zone_id`, `do_zone_id`, and `ABS(base_fare)`. One negative row cancels at most one positive row.",
                "- **`trips_main`:** All staged rows except Yellow negative rows matched to a twin (`sum(trips_main) + removed negative twins = staged rows`).",
                "- **`trips_strict`:** Excludes all `base_fare < 0` rows, all matched positive twins, and all `flag_bad_duration` rows (`<= 0` or `> 6` hours).",
                "- **Money rows (`money_trips`, `sum_base_fare`, `sum_tips`, `sum_driver_pay`, `sum_trip_seconds`, `sum_trip_miles`):** `base_fare >= 0`, not a matched twin (neither negative nor positive), `NOT flag_bad_duration`, and `NOT flag_bad_distance` (`< 0` or `> 200` miles).",
                "- **Card measures (`card_trips`, `card_fare`, `card_tips`):** Money rows for `yellow` and `green` only where `payment_type = 1` (Credit card).",
                "- **`fee_trips`:** Rows in `trips_main` with `cbd_fee > 0` for `pickup_date >= 2025-01-01`; `NULL` before 2025.",
                "",
                "## Mart Reconciliation by Service",
                "",
                "| Service | Staged Kept Rows | Removed Negative Twins | `trips_main` | `trips_strict` | `money_trips` | `fee_trips` (2025) |",
                "|---|---:|---:|---:|---:|---:|---:|",
            ]
        )

        print("=== MART RECONCILIATION SUMMARY ===")
        for service in SERVICE_PICKUP_COLS:
            svc_recs = [r for r in records if r["service"] == service]
            s_kept = sum(int(r["kept"]) for r in svc_recs)
            s_twins = sum(int(r["neg_twins"]) for r in svc_recs)
            s_main = sum(int(r["trips_main"]) for r in svc_recs)
            s_strict = sum(int(r["trips_strict"]) for r in svc_recs)
            s_money = sum(int(r["money_trips"]) for r in svc_recs)
            s_fee = sum(int(r["fee_trips"]) for r in svc_recs if r["fee_trips"] is not None)
            lines.append(
                f"| `{service}` | {s_kept:,} | {s_twins:,} | {s_main:,} | {s_strict:,} | {s_money:,} | {s_fee:,} |"
            )
            print(
                f"{service}: kept={s_kept:,}, neg_twins={s_twins:,}, trips_main={s_main:,}, "
                f"trips_strict={s_strict:,}, money_trips={s_money:,}, fee_trips={s_fee:,}"
            )
        lines.append("")

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"Reconciliation passed for all {len(records)} file(s). Wrote {REPORT_PATH.as_posix()}")


if __name__ == "__main__":
    main()
