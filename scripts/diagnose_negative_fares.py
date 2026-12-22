"""Diagnose Yellow taxi negative fares and bad durations using DuckDB only."""

from __future__ import annotations

from pathlib import Path
import sys

import duckdb

DB_PATH = Path("data/warehouse/nyc.duckdb")
ZONES_CSV = Path("docs/zone_classification.csv")
REPORT_PATH = Path("docs/negative_fares.md")
RAW_GLOB = "data/raw/yellow_tripdata_202*-*.parquet"

VENDOR_LABELS = {
    1: "Creative Mobile Technologies, LLC",
    2: "Curb Mobility, LLC",
    6: "Myle Technologies Inc",
    7: "Helix",
}

PAYMENT_LABELS = {
    0: "Flex Fare trip",
    1: "Credit card",
    2: "Cash",
    3: "No charge",
    4: "Dispute",
    5: "Unknown",
    6: "Voided trip",
}

SCOPED_CTE = f"""
WITH scoped AS (
    SELECT
        VendorID,
        regexp_extract(filename, '(\\d{{4}}-\\d{{2}})\\.parquet$', 1) AS file_month,
        tpep_pickup_datetime,
        tpep_dropoff_datetime,
        PULocationID,
        DOLocationID,
        payment_type,
        fare_amount
    FROM read_parquet('{RAW_GLOB}', union_by_name = true, filename = true)
    WHERE tpep_pickup_datetime IS NOT NULL
      AND strftime(tpep_pickup_datetime, '%Y-%m') = regexp_extract(filename, '(\\d{{4}}-\\d{{2}})\\.parquet$', 1)
      AND PULocationID IS NOT NULL
      AND DOLocationID IS NOT NULL
)
"""


def main() -> None:
    """Run Yellow negative fare and bad duration diagnostics and write docs/negative_fares.md."""
    if not DB_PATH.exists():
        print(f"ERROR: Missing {DB_PATH.as_posix()}. Run dbt first.", file=sys.stderr)
        sys.exit(1)
    if not ZONES_CSV.exists():
        print(f"ERROR: Missing {ZONES_CSV.as_posix()}.", file=sys.stderr)
        sys.exit(1)

    wh_con = duckdb.connect(str(DB_PATH), read_only=True)
    stg_yellow_count, stg_yellow_neg, stg_yellow_bad_dur = wh_con.execute(
        """
        SELECT
            COUNT(*),
            COUNT(*) FILTER (WHERE flag_negative_fare),
            COUNT(*) FILTER (WHERE flag_bad_duration)
        FROM stg_yellow
        """
    ).fetchone()
    wh_con.close()

    con = duckdb.connect()
    con.execute("SET memory_limit = '9.4GB'")
    con.execute("SET temp_directory = 'data/warehouse/duckdb_tmp'")

    raw_scoped_count, raw_scoped_neg = con.execute(
        SCOPED_CTE
        + """
        SELECT
            COUNT(*),
            COUNT(*) FILTER (WHERE fare_amount < 0)
        FROM scoped
        """
    ).fetchone()

    if int(raw_scoped_count) != int(stg_yellow_count) or int(raw_scoped_neg) != int(stg_yellow_neg):
        print(
            f"ERROR: Scope mismatch with stg_yellow: raw_scoped=({raw_scoped_count}, {raw_scoped_neg}) "
            f"!= stg_yellow=({stg_yellow_count}, {stg_yellow_neg})",
            file=sys.stderr,
        )
        sys.exit(1)

    # a. Negative rows and % by month
    monthly_rows = con.execute(
        SCOPED_CTE
        + """
        SELECT
            file_month,
            COUNT(*) AS total_rows,
            COUNT(*) FILTER (WHERE fare_amount < 0) AS neg_rows
        FROM scoped
        GROUP BY file_month
        ORDER BY file_month
        """
    ).fetchall()

    # b. Breakdown by payment_type and VendorID
    vendor_payment_rows = con.execute(
        SCOPED_CTE
        + """
        SELECT
            VendorID,
            payment_type,
            COUNT(*) AS total_rows,
            COUNT(*) FILTER (WHERE fare_amount < 0) AS neg_rows
        FROM scoped
        GROUP BY VendorID, payment_type
        ORDER BY VendorID, payment_type
        """
    ).fetchall()

    vendor_summary_rows = con.execute(
        SCOPED_CTE
        + """
        SELECT
            VendorID,
            COUNT(*) AS total_rows,
            COUNT(*) FILTER (WHERE fare_amount < 0) AS neg_rows
        FROM scoped
        GROUP BY VendorID
        ORDER BY VendorID
        """
    ).fetchall()

    # c. Twin check
    twin_row = con.execute(
        SCOPED_CTE
        + """,
        neg_keys AS (
            SELECT
                VendorID,
                tpep_pickup_datetime,
                tpep_dropoff_datetime,
                PULocationID,
                DOLocationID,
                ABS(fare_amount) AS abs_fare,
                COUNT(*) AS neg_cnt
            FROM scoped
            WHERE fare_amount < 0
            GROUP BY 1, 2, 3, 4, 5, 6
        ),
        pos_counts AS (
            SELECT
                s.VendorID,
                s.tpep_pickup_datetime,
                s.tpep_dropoff_datetime,
                s.PULocationID,
                s.DOLocationID,
                s.fare_amount AS abs_fare,
                COUNT(*) AS pos_cnt
            FROM scoped s
            INNER JOIN neg_keys nk
              ON s.VendorID IS NOT DISTINCT FROM nk.VendorID
             AND s.tpep_pickup_datetime = nk.tpep_pickup_datetime
             AND s.tpep_dropoff_datetime IS NOT DISTINCT FROM nk.tpep_dropoff_datetime
             AND s.PULocationID = nk.PULocationID
             AND s.DOLocationID = nk.DOLocationID
             AND s.fare_amount = nk.abs_fare
            WHERE s.fare_amount > 0
            GROUP BY 1, 2, 3, 4, 5, 6
        )
        SELECT
            SUM(nk.neg_cnt) AS total_neg_rows,
            COALESCE(SUM(nk.neg_cnt) FILTER (WHERE COALESCE(pc.pos_cnt, 0) > 0), 0) AS neg_rows_with_twin,
            COALESCE(SUM(nk.neg_cnt) FILTER (WHERE COALESCE(pc.pos_cnt, 0) = 0), 0) AS neg_rows_without_twin,
            COALESCE(SUM(nk.neg_cnt) FILTER (WHERE nk.neg_cnt = 1 AND pc.pos_cnt = 1), 0) AS one_to_one_neg_rows,
            COALESCE(SUM(nk.neg_cnt) FILTER (WHERE COALESCE(pc.pos_cnt, 0) > 0 AND NOT (nk.neg_cnt = 1 AND pc.pos_cnt = 1)), 0) AS multi_match_neg_rows,
            COUNT(*) FILTER (WHERE nk.neg_cnt = 1 AND pc.pos_cnt = 1) AS one_to_one_twin_keys,
            COUNT(*) FILTER (WHERE COALESCE(pc.pos_cnt, 0) > 0 AND NOT (nk.neg_cnt = 1 AND pc.pos_cnt = 1)) AS multi_match_twin_keys,
            COALESCE(SUM(nk.neg_cnt) FILTER (WHERE nk.neg_cnt > 1 AND pc.pos_cnt = 1), 0) AS multi_neg_single_pos_rows,
            COALESCE(SUM(nk.neg_cnt) FILTER (WHERE COALESCE(pc.pos_cnt, 0) > 1), 0) AS neg_rows_multi_pos
        FROM neg_keys nk
        LEFT JOIN pos_counts pc
          ON nk.VendorID IS NOT DISTINCT FROM pc.VendorID
         AND nk.tpep_pickup_datetime = pc.tpep_pickup_datetime
         AND nk.tpep_dropoff_datetime IS NOT DISTINCT FROM pc.tpep_dropoff_datetime
         AND nk.PULocationID = pc.PULocationID
         AND nk.DOLocationID = pc.DOLocationID
         AND nk.abs_fare = pc.abs_fare
        """
    ).fetchone()

    # d. Negative % by zone group of pickup zone, 2024 vs 2025
    zone_group_rows = con.execute(
        SCOPED_CTE
        + f""",
        zones AS (
            SELECT
                CAST("LocationID" AS INTEGER) AS LocationID,
                CAST(approved AS VARCHAR) AS zone_group
            FROM read_csv('{ZONES_CSV.as_posix()}', header = true, auto_detect = true)
        )
        SELECT
            z.zone_group,
            COUNT(*) FILTER (WHERE LEFT(s.file_month, 4) = '2024') AS rows_2024,
            COUNT(*) FILTER (WHERE LEFT(s.file_month, 4) = '2024' AND s.fare_amount < 0) AS neg_2024,
            COUNT(*) FILTER (WHERE LEFT(s.file_month, 4) = '2025') AS rows_2025,
            COUNT(*) FILTER (WHERE LEFT(s.file_month, 4) = '2025' AND s.fare_amount < 0) AS neg_2025
        FROM scoped s
        JOIN zones z ON s.PULocationID = z.LocationID
        GROUP BY z.zone_group
        ORDER BY z.zone_group
        """
    ).fetchall()

    # e. flag_bad_duration breakdown
    bad_dur_row = con.execute(
        SCOPED_CTE
        + """
        , durations AS (
            SELECT
                date_diff('second', tpep_pickup_datetime, tpep_dropoff_datetime) AS dur_sec
            FROM scoped
        )
        SELECT
            COUNT(*) FILTER (WHERE dur_sec IS NULL OR dur_sec <= 0 OR dur_sec > 21600) AS total_bad_duration,
            COUNT(*) FILTER (WHERE dur_sec = 0) AS exactly_zero,
            COUNT(*) FILTER (WHERE dur_sec < 0) AS negative_duration,
            COUNT(*) FILTER (WHERE dur_sec > 21600) AS over_6_hours,
            COUNT(*) FILTER (WHERE dur_sec IS NULL) AS null_dropoff
        FROM durations
        """
    ).fetchone()

    if int(bad_dur_row[0]) != int(stg_yellow_bad_dur):
        print(
            f"ERROR: flag_bad_duration mismatch: {bad_dur_row[0]} != stg_yellow {stg_yellow_bad_dur}",
            file=sys.stderr,
        )
        sys.exit(1)

    total_rows = int(raw_scoped_count)
    total_neg = int(raw_scoped_neg)
    total_neg_pct = 100.0 * total_neg / total_rows

    lines = [
        "# Yellow Taxi Negative Fare & Bad Duration Diagnosis (2024-01 to 2025-12)",
        "",
        f"Scope: staging-equivalent Yellow rows (`{total_rows:,}` rows across 24 files, matching `stg_yellow`; "
        f"`{total_neg:,}` rows with `base_fare < 0`, or `{total_neg_pct:.2f}%`).",
        "",
        "## a. Negative Fare Rows and % by Month",
        "",
        "| Month | Total Rows | Negative Fare Rows | Negative % |",
        "|---|---:|---:|---:|",
    ]
    for fm, tot, neg in monthly_rows:
        pct = 100.0 * neg / tot if tot else 0.0
        lines.append(f"| `{fm}` | {tot:,} | {neg:,} | {pct:.2f}% |")
    lines.append(f"| **Total** | **{total_rows:,}** | **{total_neg:,}** | **{total_neg_pct:.2f}%** |")

    lines.extend(
        [
            "",
            "## b. Breakdown by `VendorID` and `payment_type`",
            "",
            "Code meanings from `data_dictionary_trip_records_yellow.pdf`.",
            "",
            "### By `VendorID`",
            "",
            "| `VendorID` | Meaning | Total Rows | Negative Fare Rows | Negative % (within Vendor) | Share of All Negative Rows |",
            "|---:|---|---:|---:|---:|---:|",
        ]
    )
    for vid, tot, neg in vendor_summary_rows:
        vlabel = VENDOR_LABELS.get(vid, "Unlisted")
        vpct = 100.0 * neg / tot if tot else 0.0
        nshare = 100.0 * neg / total_neg if total_neg else 0.0
        lines.append(f"| `{vid}` | {vlabel} | {tot:,} | {neg:,} | {vpct:.2f}% | {nshare:.2f}% |")

    lines.extend(
        [
            "",
            "### By `VendorID` and `payment_type`",
            "",
            "| `VendorID` | Vendor Meaning | `payment_type` | Payment Meaning | Total Rows | Negative Fare Rows | Negative % (within Cell) | Share of All Negative Rows |",
            "|---:|---|---:|---|---:|---:|---:|---:|",
        ]
    )
    for vid, ptype, tot, neg in vendor_payment_rows:
        vlabel = VENDOR_LABELS.get(vid, "Unlisted")
        plabel = PAYMENT_LABELS.get(ptype, "Unlisted")
        cpct = 100.0 * neg / tot if tot else 0.0
        nshare = 100.0 * neg / total_neg if total_neg else 0.0
        lines.append(
            f"| `{vid}` | {vlabel} | `{ptype}` | {plabel} | {tot:,} | {neg:,} | {cpct:.2f}% | {nshare:.2f}% |"
        )

    (
        t_neg,
        t_with_twin,
        t_without_twin,
        t_1to1_rows,
        t_multi_rows,
        t_1to1_keys,
        t_multi_keys,
        t_multi_neg_1pos,
        t_multi_pos,
    ) = [int(x) for x in twin_row]
    twin_pct = 100.0 * t_with_twin / t_neg if t_neg else 0.0

    lines.extend(
        [
            "",
            "## c. Opposite-Sign Twin Analysis",
            "",
            "Twin definition: same `VendorID`, `tpep_pickup_datetime`, `tpep_dropoff_datetime`, `PULocationID`, `DOLocationID`, and `fare_amount = -neg.fare_amount`.",
            "",
            "| Metric | Count | % of Negative Rows |",
            "|---|---:|---:|",
            f"| Total negative fare rows | {t_neg:,} | 100.00% |",
            f"| Negative rows with at least one positive twin | {t_with_twin:,} | {twin_pct:.2f}% |",
            f"| Negative rows with no positive twin | {t_without_twin:,} | {100.0 - twin_pct:.2f}% |",
            f"| One-to-one twin negative rows (`neg_cnt = 1` and `pos_cnt = 1`, across `{t_1to1_keys:,}` keys) | {t_1to1_rows:,} | {100.0 * t_1to1_rows / t_neg:.2f}% |",
            f"| Multi-row twin negative rows (`neg_cnt > 1` or `pos_cnt > 1`, across `{t_multi_keys:,}` keys) | {t_multi_rows:,} | {100.0 * t_multi_rows / t_neg:.2f}% |",
            f"| — Breakdown: `neg_cnt > 1` & `pos_cnt = 1` | {t_multi_neg_1pos:,} | {100.0 * t_multi_neg_1pos / t_neg:.2f}% |",
            f"| — Breakdown: `pos_cnt > 1` | {t_multi_pos:,} | {100.0 * t_multi_pos / t_neg:.2f}% |",
            "",
            "## d. Negative Fare % by Pickup `zone_group` (2024 vs 2025)",
            "",
            "| Pickup `zone_group` | 2024 Rows | 2024 Negative Rows | 2024 Negative % | 2025 Rows | 2025 Negative Rows | 2025 Negative % |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for grp, r24, n24, r25, n25 in zone_group_rows:
        p24 = 100.0 * n24 / r24 if r24 else 0.0
        p25 = 100.0 * n25 / r25 if r25 else 0.0
        lines.append(
            f"| `{grp}` | {r24:,} | {n24:,} | {p24:.2f}% | {r25:,} | {n25:,} | {p25:.2f}% |"
        )

    bd_total, bd_zero, bd_neg, bd_over6, bd_null = [int(x) for x in bad_dur_row]
    lines.extend(
        [
            "",
            "## e. Yellow `flag_bad_duration` Breakdown",
            "",
            "| Category | Rows | % of `flag_bad_duration` |",
            "|---|---:|---:|",
            f"| Duration exactly `0` seconds | {bd_zero:,} | {100.0 * bd_zero / bd_total:.2f}% |",
            f"| Duration negative (`< 0` seconds) | {bd_neg:,} | {100.0 * bd_neg / bd_total:.2f}% |",
            f"| Duration over 6 hours (`> 21,600` seconds) | {bd_over6:,} | {100.0 * bd_over6 / bd_total:.2f}% |",
            f"| Null dropoff timestamp | {bd_null:,} | {100.0 * bd_null / bd_total:.2f}% |",
            f"| **Total `flag_bad_duration`** | **{bd_total:,}** | **100.00%** |",
        ]
    )

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {REPORT_PATH.as_posix()} (verified against stg_yellow: {total_rows:,} rows, {total_neg:,} negative fares, {bd_total:,} bad duration).")


if __name__ == "__main__":
    main()
