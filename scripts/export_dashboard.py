"""Export small aggregated CSVs and parsed model estimates to dashboard/data/ for Power BI."""

from __future__ import annotations

import math
from pathlib import Path
import re
import sys

import duckdb
import pandas as pd

DB_PATH = Path("data/warehouse/nyc.duckdb")
OUT_DIR = Path("dashboard/data")
DID_RESULTS_PATH = Path("docs/did_results.md")
PREPERIOD_RESULTS_PATH = Path("docs/preperiod_results.md")
OUTCOME_RESULTS_PATH = Path("docs/outcome_results.md")


def parse_float(text: str) -> float:
    """Parse signed float or percentage string (stripping %, pp, commas, backticks)."""
    cleaned = (
        text.replace("`", "")
        .replace("%", "")
        .replace("pp", "")
        .replace(",", "")
        .strip()
    )
    return float(cleaned)


def parse_ci_pair(text: str) -> tuple[float, float]:
    """Parse '[low, high]' or '[low, high] pp' into (low, high) floats."""
    cleaned = text.replace("pp", "").replace("%", "").strip()
    m = re.search(r"\[\s*([^,\]]+)\s*,\s*([^\]]+)\s*\]", cleaned)
    if not m:
        raise ValueError(f"Could not parse CI range from: {text!r}")
    return parse_float(m.group(1)), parse_float(m.group(2))


def parse_markdown_table_rows(lines: list[str], header_prefix: str) -> list[list[str]]:
    """Return split cell rows for the markdown table whose header starts with header_prefix."""
    rows: list[list[str]] = []
    in_table = False
    for line in lines:
        stripped = line.strip()
        if not in_table:
            if stripped.startswith(header_prefix):
                in_table = True
            continue
        if not stripped.startswith("|"):
            if rows:
                break
            continue
        if re.match(r"^\|\s*[-:]+", stripped):
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        rows.append(cells)
    return rows


def strip_bold_and_ticks(text: str) -> str:
    """Remove markdown bold markers and backticks."""
    return text.replace("**", "").replace("`", "").strip()


def parse_did_results(path: Path) -> list[dict[str, object]]:
    """Parse M1, M3, R1-R3, S1-S2 estimates from docs/did_results.md."""
    lines = path.read_text(encoding="utf-8").splitlines()
    rows = parse_markdown_table_rows(
        lines,
        "| Spec | Description | Beta | Clustered SE |",
    )
    records: list[dict[str, object]] = []
    for cells in rows:
        spec = strip_bold_and_ticks(cells[0])
        desc = strip_bold_and_ticks(cells[1])
        beta = parse_float(cells[2])
        se = parse_float(cells[3])
        b_low, b_high = parse_ci_pair(cells[4])
        pct = parse_float(cells[5])
        p_low, p_high = parse_ci_pair(cells[6])
        pval = parse_float(cells[7])
        nobs = int(parse_float(cells[8]))
        weighting = "2024_daily_trips" if spec == "R2" else "unweighted"
        note = (
            f"Step 5a 2024-2025 TWFE ({desc}); pre-2025 trend/placebo checks failed "
            "so superseded by Step 5b P2."
        )
        records.append(
            {
                "outcome": "Trips (2024-2025 TWFE)",
                "spec": spec,
                "source_doc": path.as_posix(),
                "is_headline": False,
                "weighting": weighting,
                "estimate": pct,
                "ci_low": p_low,
                "ci_high": p_high,
                "unit": "percent",
                "beta_log": beta,
                "beta_ci_low": b_low,
                "beta_ci_high": b_high,
                "se": se,
                "p_value": pval,
                "n_obs": nobs,
                "evidence_note": note,
            }
        )
    if len(records) != 7:
        raise ValueError(f"Expected 7 rows from {path}, got {len(records)}")
    return records


def parse_preperiod_results(path: Path) -> list[dict[str, object]]:
    """Parse P1-placebo, P1-real, and P2 (stacked) from docs/preperiod_results.md."""
    lines = path.read_text(encoding="utf-8").splitlines()
    rows = parse_markdown_table_rows(
        lines,
        "| Model | Comparison | Beta | Clustered SE |",
    )
    records: list[dict[str, object]] = []
    for cells in rows:
        spec = strip_bold_and_ticks(cells[0])
        comp = strip_bold_and_ticks(cells[1])
        beta = parse_float(cells[2])
        se = parse_float(cells[3])
        b_low, b_high = parse_ci_pair(cells[4])
        pct = parse_float(cells[5])
        p_low, p_high = parse_ci_pair(cells[6])
        pval = parse_float(cells[7])
        nobs = int(parse_float(cells[8]))
        is_headline = spec == "P2 (stacked)"
        if is_headline:
            note = (
                f"no clearly detectable additional change "
                f"(P2={pct:+.2f}%, p={pval:.4g}; assumes 2023->2024 drift continues)"
            )
        else:
            note = f"Step 5b {comp}: {pct:+.2f}% (p={pval:.4g})"
        records.append(
            {
                "outcome": "Trips",
                "spec": spec,
                "source_doc": path.as_posix(),
                "is_headline": is_headline,
                "weighting": "unweighted",
                "estimate": pct,
                "ci_low": p_low,
                "ci_high": p_high,
                "unit": "percent",
                "beta_log": beta,
                "beta_ci_low": b_low,
                "beta_ci_high": b_high,
                "se": se,
                "p_value": pval,
                "n_obs": nobs,
                "evidence_note": note,
            }
        )
    if len(records) != 3:
        raise ValueError(f"Expected 3 rows from {path}, got {len(records)}")
    return records


def parse_outcome_results(path: Path) -> list[dict[str, object]]:
    """Parse O1, O2, O3 (unweighted and money_trips-weighted) from docs/outcome_results.md."""
    lines = path.read_text(encoding="utf-8").splitlines()
    records: list[dict[str, object]] = []
    current_outcome: str | None = None
    current_weighting: str | None = None

    outcome_map = {
        "O1": "Speed",
        "O2": "Driver Pay per Trip Hour",
        "O3": "Tip Rate",
    }

    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        if stripped.startswith("### O1:"):
            current_outcome = "O1"
        elif stripped.startswith("### O2:"):
            current_outcome = "O2"
        elif stripped.startswith("### O3:"):
            current_outcome = "O3"
        elif stripped == "**Unweighted (Baseline)**":
            current_weighting = "unweighted"
        elif stripped == "**Robustness: Weighted by `money_trips`**":
            current_weighting = "money_trips"
        elif current_outcome in {"O1", "O2"} and stripped.startswith("| Model | Comparison | Beta |"):
            sub_rows = parse_markdown_table_rows(lines[i:], "| Model | Comparison | Beta |")
            for cells in sub_rows:
                spec = strip_bold_and_ticks(cells[0])
                comp = strip_bold_and_ticks(cells[1])
                beta = parse_float(cells[2])
                se = parse_float(cells[3])
                b_low, b_high = parse_ci_pair(cells[4])
                pct = parse_float(cells[5])
                p_low, p_high = parse_ci_pair(cells[6])
                pval = parse_float(cells[7])
                nobs = int(parse_float(cells[8]))
                is_headline = (spec == "P2 (headline)") and (current_weighting == "unweighted")
                if current_outcome == "O1":
                    note = (
                        f"rose relative to control; fades over 2025 (exploratory). "
                        f"Measured only on Uber/Lyft trips picked up in these zones ({spec}, {current_weighting})."
                    )
                else:
                    note = (
                        f"sensitive to baseline. Pay is per trip hour and excludes waiting time "
                        f"({spec}, {current_weighting})."
                    )
                records.append(
                    {
                        "outcome": outcome_map[current_outcome],
                        "spec": f"{current_outcome} {spec}",
                        "source_doc": path.as_posix(),
                        "is_headline": is_headline,
                        "weighting": current_weighting,
                        "estimate": pct,
                        "ci_low": p_low,
                        "ci_high": p_high,
                        "unit": "percent",
                        "beta_log": beta,
                        "beta_ci_low": b_low,
                        "beta_ci_high": b_high,
                        "se": se,
                        "p_value": pval,
                        "n_obs": nobs,
                        "evidence_note": note,
                    }
                )
        elif current_outcome == "O3" and stripped.startswith("| Model | Comparison | Estimate (pp) |"):
            sub_rows = parse_markdown_table_rows(lines[i:], "| Model | Comparison | Estimate (pp) |")
            for cells in sub_rows:
                spec = strip_bold_and_ticks(cells[0])
                est_pp = parse_float(cells[2])
                se_pp = parse_float(cells[3])
                ci_low_pp, ci_high_pp = parse_ci_pair(cells[4])
                pval = parse_float(cells[5])
                nobs = int(parse_float(cells[6]))
                is_headline = (spec == "P2 (headline)") and (current_weighting == "unweighted")
                note = f"no detectable change ({spec}, {current_weighting}, p={pval:.4g})."
                records.append(
                    {
                        "outcome": outcome_map[current_outcome],
                        "spec": f"{current_outcome} {spec}",
                        "source_doc": path.as_posix(),
                        "is_headline": is_headline,
                        "weighting": current_weighting,
                        "estimate": est_pp,
                        "ci_low": ci_low_pp,
                        "ci_high": ci_high_pp,
                        "unit": "pp",
                        "beta_log": float("nan"),
                        "beta_ci_low": float("nan"),
                        "beta_ci_high": float("nan"),
                        "se": se_pp,
                        "p_value": pval,
                        "n_obs": nobs,
                        "evidence_note": note,
                    }
                )
        i += 1

    if len(records) != 18:
        raise ValueError(f"Expected 18 rows from {path}, got {len(records)}")
    return records


def export_tables(con: duckdb.DuckDBPyConnection) -> dict[str, Path]:
    """Query mart_zone_hour and stg_zones and write CSVs to dashboard/data/."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    monthly_df = con.execute(
        """
        SELECT
            EXTRACT(YEAR FROM pickup_date)::INT AS year,
            EXTRACT(MONTH FROM pickup_date)::INT AS month,
            service,
            pu_group,
            (
                pu_group = 'treated'
                OR (pu_group = 'control' AND do_group NOT IN ('treated', 'excluded'))
            ) AS in_did_sample,
            SUM(trips_main)::BIGINT AS trips_main,
            SUM(money_trips)::BIGINT AS money_trips,
            SUM(sum_trip_miles) AS miles,
            SUM(sum_trip_seconds)::BIGINT AS seconds,
            SUM(sum_driver_pay) AS driver_pay,
            SUM(sum_tips) AS tips,
            SUM(sum_base_fare) AS base_fare
        FROM mart_zone_hour
        GROUP BY 1, 2, 3, 4, 5
        ORDER BY 1, 2, 3, 4, 5
        """
    ).fetchdf()

    zones_df = con.execute(
        """
        SELECT
            LocationID::INT AS zone_id,
            zone AS zone_name,
            borough,
            zone_group
        FROM stg_zones
        ORDER BY 1
        """
    ).fetchdf()

    zone_year_df = con.execute(
        """
        SELECT
            pu_zone_id::INT AS zone_id,
            EXTRACT(YEAR FROM pickup_date)::INT AS year,
            (
                pu_group = 'treated'
                OR (pu_group = 'control' AND do_group NOT IN ('treated', 'excluded'))
            ) AS in_did_sample,
            SUM(trips_main)::BIGINT AS trips_main,
            SUM(money_trips)::BIGINT AS money_trips,
            SUM(sum_trip_miles) AS miles,
            SUM(sum_trip_seconds)::BIGINT AS seconds,
            SUM(sum_driver_pay) AS driver_pay,
            SUM(sum_tips) AS tips,
            SUM(sum_base_fare) AS base_fare
        FROM mart_zone_hour
        WHERE service = 'fhvhv'
        GROUP BY 1, 2, 3
        ORDER BY 2, 1, 3
        """
    ).fetchdf()

    # Keep Nullable Int64 for seconds so Yellow/Green NULL stays blank in CSV (not 0 or NaN float)
    monthly_df["seconds"] = monthly_df["seconds"].astype("Int64")
    zone_year_df["seconds"] = zone_year_df["seconds"].astype("Int64")

    estimates_records = (
        parse_preperiod_results(PREPERIOD_RESULTS_PATH)
        + parse_outcome_results(OUTCOME_RESULTS_PATH)
        + parse_did_results(DID_RESULTS_PATH)
    )
    estimates_df = pd.DataFrame(estimates_records)

    paths = {
        "monthly": OUT_DIR / "monthly.csv",
        "zones": OUT_DIR / "zones.csv",
        "zone_year": OUT_DIR / "zone_year.csv",
        "estimates": OUT_DIR / "estimates.csv",
    }
    monthly_df.to_csv(paths["monthly"], index=False)
    zones_df.to_csv(paths["zones"], index=False)
    zone_year_df.to_csv(paths["zone_year"], index=False)
    estimates_df.to_csv(paths["estimates"], index=False)
    return paths


def verify_exports(con: duckdb.DuckDBPyConnection, paths: dict[str, Path]) -> None:
    """Verify exported CSV totals against mart_zone_hour and print reconciliation."""
    monthly_df = pd.read_csv(paths["monthly"])
    zone_year_df = pd.read_csv(paths["zone_year"])
    zones_df = pd.read_csv(paths["zones"])
    estimates_df = pd.read_csv(paths["estimates"])

    mart_by_sy = con.execute(
        """
        SELECT
            service,
            EXTRACT(YEAR FROM pickup_date)::INT AS year,
            SUM(trips_main)::BIGINT AS trips_main,
            SUM(money_trips)::BIGINT AS money_trips,
            SUM(sum_trip_miles) AS miles,
            SUM(sum_trip_seconds)::BIGINT AS seconds,
            SUM(sum_driver_pay) AS driver_pay,
            SUM(sum_tips) AS tips,
            SUM(sum_base_fare) AS base_fare
        FROM mart_zone_hour
        GROUP BY 1, 2
        ORDER BY 1, 2
        """
    ).fetchdf()

    sum_cols = ["trips_main", "money_trips", "miles", "seconds", "driver_pay", "tips", "base_fare"]
    csv_by_sy = (
        monthly_df.groupby(["service", "year"], as_index=False)[sum_cols]
        .sum(min_count=1)
        .sort_values(["service", "year"])
        .reset_index(drop=True)
    )

    print("=== Reconciliation: monthly.csv vs mart_zone_hour (by service, year) ===")
    for idx, row in mart_by_sy.iterrows():
        c_row = csv_by_sy.iloc[idx]
        assert row["service"] == c_row["service"] and int(row["year"]) == int(c_row["year"])
        diffs = {}
        for col in sum_cols:
            m_val = row[col]
            c_val = c_row[col]
            if pd.isna(m_val) and pd.isna(c_val):
                diffs[col] = 0.0
            else:
                diff = abs(float(m_val) - float(c_val))
                tol = 1e-3 if col in {"miles", "driver_pay", "tips", "base_fare"} else 0.0
                if diff > tol:
                    raise AssertionError(
                        f"Mismatch for {row['service']} {row['year']} {col}: "
                        f"mart={m_val}, csv={c_val}, diff={diff}"
                    )
                diffs[col] = diff
        print(
            f"  {row['service']:6s} {int(row['year'])}: "
            f"trips_main={int(row['trips_main']):,}, money_trips={int(row['money_trips']):,}, "
            f"miles={float(row['miles']):,.2f}, base_fare={float(row['base_fare']):,.2f}, "
            f"max_abs_diff={max(diffs.values()):.3g}"
        )

    mart_grand = con.execute(
        """
        SELECT
            SUM(trips_main)::BIGINT AS trips_main,
            SUM(money_trips)::BIGINT AS money_trips,
            SUM(sum_trip_miles) AS miles,
            SUM(sum_trip_seconds)::BIGINT AS seconds,
            SUM(sum_driver_pay) AS driver_pay,
            SUM(sum_tips) AS tips,
            SUM(sum_base_fare) AS base_fare
        FROM mart_zone_hour
        """
    ).fetchdf().iloc[0]

    print("\n=== Grand Total Check (all services, all years) ===")
    for col in sum_cols:
        m_val = float(mart_grand[col])
        c_val = float(monthly_df[col].sum())
        diff = abs(m_val - c_val)
        tol = 1e-2 if col in {"miles", "driver_pay", "tips", "base_fare"} else 0.0
        if diff > tol:
            raise AssertionError(f"Grand total mismatch for {col}: mart={m_val}, csv={c_val}")
        print(f"  {col:12s}: mart={m_val:,.4f} | monthly.csv={c_val:,.4f} | diff={diff:.6g}")

    print("\n=== Reconciliation: zone_year.csv vs mart_zone_hour (fhvhv by year) ===")
    zy_by_y = zone_year_df.groupby("year", as_index=False)[sum_cols].sum(min_count=1).sort_values("year")
    mart_fhv = mart_by_sy.loc[mart_by_sy["service"] == "fhvhv"].sort_values("year").reset_index(drop=True)
    for idx, row in mart_fhv.iterrows():
        z_row = zy_by_y.iloc[idx]
        assert int(row["year"]) == int(z_row["year"])
        for col in sum_cols:
            diff = abs(float(row[col]) - float(z_row[col]))
            tol = 1e-3 if col in {"miles", "driver_pay", "tips", "base_fare"} else 0.0
            if diff > tol:
                raise AssertionError(f"zone_year mismatch {row['year']} {col}: diff={diff}")
        print(
            f"  fhvhv {int(row['year'])}: trips_main={int(z_row['trips_main']):,}, "
            f"driver_pay={float(z_row['driver_pay']):,.2f} (matches mart)"
        )

    print("\n=== Row Counts & File Sizes ===")
    print(f"  zones.csv    : {len(zones_df):,} rows, {paths['zones'].stat().st_size:,} bytes")
    print(f"  monthly.csv  : {len(monthly_df):,} rows, {paths['monthly'].stat().st_size:,} bytes")
    print(f"  zone_year.csv: {len(zone_year_df):,} rows, {paths['zone_year'].stat().st_size:,} bytes")
    print(f"  estimates.csv: {len(estimates_df):,} rows, {paths['estimates'].stat().st_size:,} bytes")


def main() -> None:
    """Export dashboard CSVs and verify totals against mart_zone_hour."""
    if not DB_PATH.exists():
        print(f"ERROR: Missing {DB_PATH.as_posix()}", file=sys.stderr)
        sys.exit(1)

    con = duckdb.connect(str(DB_PATH), read_only=True)
    paths = export_tables(con)
    verify_exports(con, paths)


if __name__ == "__main__":
    main()
