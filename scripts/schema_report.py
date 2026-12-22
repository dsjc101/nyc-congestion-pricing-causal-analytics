"""Generate docs/schema_report.md from raw TLC parquet files using DuckDB only."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import sys

import duckdb

RAW_DIR = Path("data/raw")
REPORT_PATH = Path("docs/schema_report.md")
MONTHS = [f"{year}-{month:02d}" for year in (2024, 2025) for month in range(1, 13)]

SERVICE_PICKUP_COLS = {
    "yellow": "tpep_pickup_datetime",
    "green": "lpep_pickup_datetime",
    "fhvhv": "pickup_datetime",
}


def next_month_str(month: str) -> str:
    """Return YYYY-MM-01 00:00:00 for the month following YYYY-MM."""
    year, mon = map(int, month.split("-"))
    if mon == 12:
        return f"{year + 1}-01-01 00:00:00"
    return f"{year}-{mon + 1:02d}-01 00:00:00"


def describe_parquet(con: duckdb.DuckDBPyConnection, path: Path) -> list[tuple[str, str]]:
    """Return ordered (column_name, column_type) pairs from DuckDB DESCRIBE."""
    sql = f"DESCRIBE SELECT * FROM read_parquet('{path.as_posix()}')"
    return [(row[0], row[1]) for row in con.execute(sql).fetchall()]


def count_rows_and_out_of_month(
    con: duckdb.DuckDBPyConnection, path: Path, pickup_col: str, month: str
) -> dict[str, object]:
    """Count total rows and rows with pickup timestamp outside [month_start, next_month_start)."""
    month_start = f"{month}-01 00:00:00"
    month_end = next_month_str(month)
    sql = f"""
        SELECT
            COUNT(*) AS total_rows,
            COUNT(*) FILTER (
                WHERE "{pickup_col}" < TIMESTAMP '{month_start}'
                   OR "{pickup_col}" >= TIMESTAMP '{month_end}'
            ) AS out_of_month_rows,
            COUNT(*) FILTER (WHERE "{pickup_col}" < TIMESTAMP '{month_start}') AS before_month_rows,
            COUNT(*) FILTER (WHERE "{pickup_col}" >= TIMESTAMP '{month_end}') AS after_month_rows,
            COUNT(*) FILTER (WHERE "{pickup_col}" IS NULL) AS null_pickup_rows,
            MIN("{pickup_col}") AS min_pickup,
            MAX("{pickup_col}") AS max_pickup
        FROM read_parquet('{path.as_posix()}')
    """
    row = con.execute(sql).fetchone()
    return {
        "total_rows": int(row[0]),
        "out_of_month_rows": int(row[1]),
        "before_month_rows": int(row[2]),
        "after_month_rows": int(row[3]),
        "null_pickup_rows": int(row[4]),
        "min_pickup": str(row[5]) if row[5] is not None else "NULL",
        "max_pickup": str(row[6]) if row[6] is not None else "NULL",
    }


def diff_schemas(
    prev_cols: list[tuple[str, str]], curr_cols: list[tuple[str, str]]
) -> dict[str, list[str]]:
    """Compute added, removed, potential rename, type, letter-case, and order differences."""
    prev_by_lower = {name.lower(): (idx, name, dtype) for idx, (name, dtype) in enumerate(prev_cols)}
    curr_by_lower = {name.lower(): (idx, name, dtype) for idx, (name, dtype) in enumerate(curr_cols)}

    added = [
        f"`{name}` (`{dtype}`)"
        for key, (_, name, dtype) in curr_by_lower.items()
        if key not in prev_by_lower
    ]
    removed = [
        f"`{name}` (`{dtype}`)"
        for key, (_, name, dtype) in prev_by_lower.items()
        if key not in curr_by_lower
    ]

    case_changes: list[str] = []
    type_changes: list[str] = []
    for key, (_, prev_name, prev_dtype) in prev_by_lower.items():
        if key in curr_by_lower:
            _, curr_name, curr_dtype = curr_by_lower[key]
            if prev_name != curr_name:
                case_changes.append(f"`{prev_name}` -> `{curr_name}`")
            if prev_dtype != curr_dtype:
                type_changes.append(f"`{curr_name}`: `{prev_dtype}` -> `{curr_dtype}`")

    # Detect potential renames when columns are both removed and added in the same transition.
    renamed: list[str] = []
    if removed and added:
        removed_items = [
            (idx, name, dtype)
            for key, (idx, name, dtype) in prev_by_lower.items()
            if key not in curr_by_lower
        ]
        added_items = [
            (idx, name, dtype)
            for key, (idx, name, dtype) in curr_by_lower.items()
            if key not in prev_by_lower
        ]
        for r_idx, r_name, r_dtype in removed_items:
            for a_idx, a_name, a_dtype in added_items:
                if r_idx == a_idx or r_dtype == a_dtype:
                    renamed.append(f"possible `{r_name}` (`{r_dtype}`) -> `{a_name}` (`{a_dtype}`)")

    order_changed = (
        not added
        and not removed
        and [n.lower() for n, _ in prev_cols] != [n.lower() for n, _ in curr_cols]
    )

    return {
        "added": added,
        "removed": removed,
        "renamed": renamed,
        "type_changes": type_changes,
        "case_changes": case_changes,
        "order_changed": ["column order changed"] if order_changed else [],
    }


def main() -> None:
    """Inspect all 72 raw parquet files with DuckDB and write docs/schema_report.md."""
    missing = [
        RAW_DIR / f"{service}_tripdata_{month}.parquet"
        for service in SERVICE_PICKUP_COLS
        for month in MONTHS
        if not (RAW_DIR / f"{service}_tripdata_{month}.parquet").exists()
    ]
    if missing:
        print(f"ERROR: Missing {len(missing)} expected parquet file(s), e.g. {missing[0]}", file=sys.stderr)
        sys.exit(1)

    con = duckdb.connect()
    schemas: dict[str, dict[str, list[tuple[str, str]]]] = {svc: {} for svc in SERVICE_PICKUP_COLS}
    counts: dict[str, dict[str, dict[str, object]]] = {svc: {} for svc in SERVICE_PICKUP_COLS}

    for service, pickup_col in SERVICE_PICKUP_COLS.items():
        for month in MONTHS:
            path = RAW_DIR / f"{service}_tripdata_{month}.parquet"
            cols = describe_parquet(con, path)
            col_names = [name for name, _ in cols]
            if pickup_col not in col_names:
                print(
                    f"ERROR: Expected pickup column '{pickup_col}' not found in {path.as_posix()}: {col_names}",
                    file=sys.stderr,
                )
                sys.exit(1)
            schemas[service][month] = cols
            counts[service][month] = count_rows_and_out_of_month(con, path, pickup_col, month)

    # First month where cbd_congestion_fee appears per service (case-insensitive check)
    first_cbd_month: dict[str, str] = {}
    for service in SERVICE_PICKUP_COLS:
        found = "Not present in 2024-01..2025-12"
        for month in MONTHS:
            for col_name, col_type in schemas[service][month]:
                if col_name.lower() == "cbd_congestion_fee":
                    found = f"{month} (`{col_name}`: `{col_type}`)"
                    break
            if found != "Not present in 2024-01..2025-12":
                break
        first_cbd_month[service] = found

    lines: list[str] = [
        "# TLC Raw Data Schema & Row Quality Report (2024-01 to 2025-12)",
        "",
        f"Generated from `data/raw/*.parquet` using DuckDB `{duckdb.__version__}` (read-only; no data modified).",
        "",
        "## 1. Summary: `cbd_congestion_fee` & Service Totals",
        "",
        "| Service | Pickup Column | First Month `cbd_congestion_fee` Appears | Files | Total Rows | Out-of-Month Pickup Rows | Null Pickup Rows |",
        "|---|---|---|---:|---:|---:|---:|",
    ]

    for service, pickup_col in SERVICE_PICKUP_COLS.items():
        svc_total = sum(int(counts[service][m]["total_rows"]) for m in MONTHS)
        svc_oom = sum(int(counts[service][m]["out_of_month_rows"]) for m in MONTHS)
        svc_null = sum(int(counts[service][m]["null_pickup_rows"]) for m in MONTHS)
        lines.append(
            f"| `{service}` | `{pickup_col}` | {first_cbd_month[service]} | {len(MONTHS)} | "
            f"{svc_total:,} | {svc_oom:,} | {svc_null:,} |"
        )

    lines.extend(["", "## 2. Schema Differences Between Months", ""])
    for service in SERVICE_PICKUP_COLS:
        lines.append(f"### {service}")
        lines.append("")
        any_diff = False
        for i in range(1, len(MONTHS)):
            prev_m = MONTHS[i - 1]
            curr_m = MONTHS[i]
            diffs = diff_schemas(schemas[service][prev_m], schemas[service][curr_m])
            non_empty = {k: v for k, v in diffs.items() if v}
            if non_empty:
                any_diff = True
                parts = []
                for label, key in (
                    ("Added", "added"),
                    ("Removed", "removed"),
                    ("Renamed", "renamed"),
                    ("Type changed", "type_changes"),
                    ("Letter case changed", "case_changes"),
                    ("Order", "order_changed"),
                ):
                    if non_empty.get(key):
                        parts.append(f"{label}: {', '.join(non_empty[key])}")
                lines.append(f"- **{prev_m} -> {curr_m}:** " + "; ".join(parts))
        if not any_diff:
            lines.append("- No schema differences detected across `2024-01` .. `2025-12`.")
        lines.append("")

    lines.extend(["## 3. Columns and Types per Service per Month (`DESCRIBE`)", ""])
    for service in SERVICE_PICKUP_COLS:
        lines.append(f"### {service}")
        lines.append("")
        lines.append("| Month | Column Count | Columns (`name: type`) |")
        lines.append("|---|---:|---|")
        for month in MONTHS:
            cols = schemas[service][month]
            formatted = ", ".join(f"`{name}: {dtype}`" for name, dtype in cols)
            lines.append(f"| `{month}` | {len(cols)} | {formatted} |")
        lines.append("")

    lines.extend(["## 4. Row Counts & Out-of-Month Pickup Timestamps", ""])
    for service in SERVICE_PICKUP_COLS:
        lines.append(f"### {service}")
        lines.append("")
        lines.append(
            "| Month | File | Total Rows | Out-of-Month Rows | Before Month | After Month | Null Pickup | Min Pickup | Max Pickup |"
        )
        lines.append("|---|---|---:|---:|---:|---:|---:|---|---|")
        for month in MONTHS:
            fname = f"{service}_tripdata_{month}.parquet"
            c = counts[service][month]
            lines.append(
                f"| `{month}` | `{fname}` | {c['total_rows']:,} | {c['out_of_month_rows']:,} | "
                f"{c['before_month_rows']:,} | {c['after_month_rows']:,} | {c['null_pickup_rows']:,} | "
                f"`{c['min_pickup']}` | `{c['max_pickup']}` |"
            )
        lines.append("")

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")

    # Print requested key summaries to stdout
    print(f"Wrote {REPORT_PATH.as_posix()} ({datetime.now().isoformat(timespec='seconds')})")
    print("\n=== SUMMARY ===")
    for service in SERVICE_PICKUP_COLS:
        svc_total = sum(int(counts[service][m]["total_rows"]) for m in MONTHS)
        svc_oom = sum(int(counts[service][m]["out_of_month_rows"]) for m in MONTHS)
        svc_null = sum(int(counts[service][m]["null_pickup_rows"]) for m in MONTHS)
        print(
            f"{service}: total_rows={svc_total:,}, out_of_month_rows={svc_oom:,}, "
            f"null_pickup_rows={svc_null:,}, first_cbd_congestion_fee={first_cbd_month[service]}"
        )


if __name__ == "__main__":
    main()
