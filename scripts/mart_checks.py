"""Generate docs/mart_checks.md from mart_zone_hour and stg_zones using DuckDB."""

from __future__ import annotations

from pathlib import Path
import sys

import duckdb

DB_PATH = Path("data/warehouse/nyc.duckdb")
REPORT_PATH = Path("docs/mart_checks.md")

PAYMENT_LABELS = {
    0: "Flex Fare trip",
    1: "Credit card",
    2: "Cash",
    3: "No charge",
    4: "Dispute",
    5: "Unknown",
    6: "Voided trip",
}


def main() -> None:
    """Query mart_zone_hour and write docs/mart_checks.md."""
    if not DB_PATH.exists():
        print(f"ERROR: Missing {DB_PATH.as_posix()}. Run dbt first.", file=sys.stderr)
        sys.exit(1)

    con = duckdb.connect(str(DB_PATH), read_only=True)

    mart_count = con.execute("SELECT COUNT(*) FROM mart_zone_hour").fetchone()[0]

    monthly_group_rows = con.execute(
        """
        SELECT
            service,
            pu_group,
            strftime(pickup_date, '%Y-%m') AS month,
            SUM(trips_main) AS trips_main,
            SUM(trips_strict) AS trips_strict
        FROM mart_zone_hour
        GROUP BY 1, 2, 3
        ORDER BY 1, 2, 3
        """
    ).fetchall()

    yellow_ctrl_payment_rows = con.execute(
        """
        SELECT
            strftime(pickup_date, '%Y-%m') AS month,
            payment_type,
            SUM(trips_main) AS trips_main,
            SUM(trips_strict) AS trips_strict
        FROM mart_zone_hour
        WHERE service = 'yellow'
          AND pu_group = 'control'
        GROUP BY 1, 2
        ORDER BY 1, 2 NULLS LAST
        """
    ).fetchall()

    top15_yellow_ctrl = con.execute(
        """
        SELECT
            m.pu_zone_id,
            z.borough,
            z.zone,
            SUM(m.trips_main) FILTER (WHERE EXTRACT(YEAR FROM m.pickup_date) = 2024) AS main_2024,
            SUM(m.trips_main) FILTER (WHERE EXTRACT(YEAR FROM m.pickup_date) = 2025) AS main_2025,
            COALESCE(SUM(m.trips_main) FILTER (WHERE EXTRACT(YEAR FROM m.pickup_date) = 2025), 0)
              - COALESCE(SUM(m.trips_main) FILTER (WHERE EXTRACT(YEAR FROM m.pickup_date) = 2024), 0) AS main_diff,
            SUM(m.trips_strict) FILTER (WHERE EXTRACT(YEAR FROM m.pickup_date) = 2024) AS strict_2024,
            SUM(m.trips_strict) FILTER (WHERE EXTRACT(YEAR FROM m.pickup_date) = 2025) AS strict_2025,
            COALESCE(SUM(m.trips_strict) FILTER (WHERE EXTRACT(YEAR FROM m.pickup_date) = 2025), 0)
              - COALESCE(SUM(m.trips_strict) FILTER (WHERE EXTRACT(YEAR FROM m.pickup_date) = 2024), 0) AS strict_diff
        FROM mart_zone_hour m
        JOIN stg_zones z ON m.pu_zone_id = z.LocationID
        WHERE m.service = 'yellow'
          AND m.pu_group = 'control'
        GROUP BY 1, 2, 3
        ORDER BY main_diff DESC
        LIMIT 15
        """
    ).fetchall()

    top15_all_ctrl = con.execute(
        """
        SELECT
            m.pu_zone_id,
            z.borough,
            z.zone,
            SUM(m.trips_main) FILTER (WHERE EXTRACT(YEAR FROM m.pickup_date) = 2024) AS main_2024,
            SUM(m.trips_main) FILTER (WHERE EXTRACT(YEAR FROM m.pickup_date) = 2025) AS main_2025,
            COALESCE(SUM(m.trips_main) FILTER (WHERE EXTRACT(YEAR FROM m.pickup_date) = 2025), 0)
              - COALESCE(SUM(m.trips_main) FILTER (WHERE EXTRACT(YEAR FROM m.pickup_date) = 2024), 0) AS main_diff,
            SUM(m.trips_strict) FILTER (WHERE EXTRACT(YEAR FROM m.pickup_date) = 2024) AS strict_2024,
            SUM(m.trips_strict) FILTER (WHERE EXTRACT(YEAR FROM m.pickup_date) = 2025) AS strict_2025,
            COALESCE(SUM(m.trips_strict) FILTER (WHERE EXTRACT(YEAR FROM m.pickup_date) = 2025), 0)
              - COALESCE(SUM(m.trips_strict) FILTER (WHERE EXTRACT(YEAR FROM m.pickup_date) = 2024), 0) AS strict_diff
        FROM mart_zone_hour m
        JOIN stg_zones z ON m.pu_zone_id = z.LocationID
        WHERE m.pu_group = 'control'
        GROUP BY 1, 2, 3
        ORDER BY main_diff DESC
        LIMIT 15
        """
    ).fetchall()

    lines = [
        "# Zone-Hour Mart Verification Checks (`mart_zone_hour`)",
        "",
        f"Total rows in `mart_zone_hour`: **{mart_count:,}**.",
        "",
        "## 1. Monthly `trips_main` and `trips_strict` by `service` and `pu_group`",
        "",
    ]

    for service in ("yellow", "green", "fhvhv"):
        lines.append(f"### {service}")
        lines.append("")
        lines.append("| `pu_group` | Month | `trips_main` | `trips_strict` |")
        lines.append("|---|---|---:|---:|")
        for svc, grp, m, tmain, tstrict in monthly_group_rows:
            if svc == service:
                lines.append(f"| `{grp}` | `{m}` | {int(tmain):,} | {int(tstrict):,} |")
        lines.append("")

    lines.extend(
        [
            "## 2. Yellow Control-Group Pickups by Month and `payment_type`",
            "",
            "| Month | `payment_type` | Meaning | `trips_main` | `trips_strict` |",
            "|---|---:|---|---:|---:|",
        ]
    )
    for m, ptype, tmain, tstrict in yellow_ctrl_payment_rows:
        plabel = PAYMENT_LABELS.get(ptype, "Unknown/NULL") if ptype is not None else "NULL"
        pdisp = str(ptype) if ptype is not None else "NULL"
        lines.append(f"| `{m}` | `{pdisp}` | {plabel} | {int(tmain):,} | {int(tstrict):,} |")

    lines.extend(
        [
            "",
            "## 3. Top 15 Control Zones by 2025 minus 2024 Increase",
            "",
            "### Yellow Control Pickups (Top 15 by `trips_main` Increase)",
            "",
            "| Rank | `pu_zone_id` | Borough | Zone | 2024 `trips_main` | 2025 `trips_main` | 2025 - 2024 (`trips_main`) | 2024 `trips_strict` | 2025 `trips_strict` | 2025 - 2024 (`trips_strict`) |",
            "|---:|---:|---|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for idx, (zid, boro, zname, m24, m25, mdiff, s24, s25, sdiff) in enumerate(top15_yellow_ctrl, start=1):
        lines.append(
            f"| {idx} | {zid} | {boro} | {zname} | {int(m24 or 0):,} | {int(m25 or 0):,} | {int(mdiff):+,} | "
            f"{int(s24 or 0):,} | {int(s25 or 0):,} | {int(sdiff):+,} |"
        )

    lines.extend(
        [
            "",
            "### All-Services Control Pickups (Top 15 by `trips_main` Increase)",
            "",
            "| Rank | `pu_zone_id` | Borough | Zone | 2024 `trips_main` | 2025 `trips_main` | 2025 - 2024 (`trips_main`) | 2024 `trips_strict` | 2025 `trips_strict` | 2025 - 2024 (`trips_strict`) |",
            "|---:|---:|---|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for idx, (zid, boro, zname, m24, m25, mdiff, s24, s25, sdiff) in enumerate(top15_all_ctrl, start=1):
        lines.append(
            f"| {idx} | {zid} | {boro} | {zname} | {int(m24 or 0):,} | {int(m25 or 0):,} | {int(mdiff):+,} | "
            f"{int(s24 or 0):,} | {int(s25 or 0):,} | {int(sdiff):+,} |"
        )

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {REPORT_PATH.as_posix()} (mart_zone_hour rows: {mart_count:,}).")


if __name__ == "__main__":
    main()
