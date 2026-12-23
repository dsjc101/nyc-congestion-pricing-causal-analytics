"""Run Step 5b pre-period check (P1-placebo, P1-real, P2 stacked) on HVFHV 2023-2025."""

from __future__ import annotations

import math
from pathlib import Path
import sys

import duckdb
from linearmodels.panel import PanelOLS
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

DB_PATH = Path("data/warehouse/nyc.duckdb")
RESULTS_PATH = Path("docs/preperiod_results.md")
PLOT_PATH = Path("docs/gap_by_year.png")
MONTH_ABBR = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def load_pair_panel(
    con: duckdb.DuckDBPyConnection,
    early_year: int,
    later_year: int,
) -> tuple[pd.DataFrame, dict[str, int]]:
    """Build two-year zone-day grid excluding Jan 1-4 in both years, drop zero-trip rows."""
    query = f"""
        WITH target_zones AS (
            SELECT
                LocationID AS zone_id,
                zone_group
            FROM stg_zones
            WHERE zone_group IN ('treated', 'control')
        ),
        calendar AS (
            SELECT
                CAST(d AS DATE) AS pickup_date,
                EXTRACT(YEAR FROM d)::INT AS yr,
                EXTRACT(MONTH FROM d)::INT AS cal_month,
                EXTRACT(DAY FROM d)::INT AS cal_day
            FROM generate_series(DATE '{early_year}-01-01', DATE '{later_year}-12-31', INTERVAL 1 DAY) AS t(d)
            WHERE NOT (EXTRACT(MONTH FROM d) = 1 AND EXTRACT(DAY FROM d) <= 4)
        ),
        observed AS (
            SELECT
                pu_zone_id AS zone_id,
                pickup_date,
                SUM(trips_main) AS trips
            FROM mart_zone_hour
            WHERE service = 'fhvhv'
              AND EXTRACT(YEAR FROM pickup_date) IN ({early_year}, {later_year})
              AND NOT (EXTRACT(MONTH FROM pickup_date) = 1 AND EXTRACT(DAY FROM pickup_date) <= 4)
              AND (
                  pu_group = 'treated'
                  OR (pu_group = 'control' AND do_group NOT IN ('treated', 'excluded'))
              )
            GROUP BY 1, 2
        ),
        grid AS (
            SELECT
                z.zone_id,
                z.zone_group,
                CASE WHEN z.zone_group = 'treated' THEN 1 ELSE 0 END AS is_treated,
                c.pickup_date,
                c.yr,
                c.cal_month,
                CASE WHEN c.yr = {later_year} THEN 1 ELSE 0 END AS later_year_flag,
                COALESCE(o.trips, 0) AS trips
            FROM target_zones z
            CROSS JOIN calendar c
            LEFT JOIN observed o
              ON z.zone_id = o.zone_id
             AND c.pickup_date = o.pickup_date
        )
        SELECT *
        FROM grid
        ORDER BY zone_id, pickup_date
    """
    df = con.execute(query).fetchdf()

    zero_mask = df["trips"] <= 0
    stats = {
        "grid_rows": int(len(df)),
        "zero_trip_rows": int(zero_mask.sum()),
        "zero_treat_rows": int((zero_mask & (df["is_treated"] == 1)).sum()),
        "zero_ctrl_rows": int((zero_mask & (df["is_treated"] == 0)).sum()),
        "grid_treat_zones": int(df.loc[df["is_treated"] == 1, "zone_id"].nunique()),
        "grid_ctrl_zones": int(df.loc[df["is_treated"] == 0, "zone_id"].nunique()),
    }

    df = df.loc[~zero_mask].copy()
    df["pickup_date"] = pd.to_datetime(df["pickup_date"])
    df["log_trips"] = np.log(df["trips"].astype(float))
    df["treat_later"] = df["is_treated"] * df["later_year_flag"]
    df["zone_cal_month"] = df["zone_id"].astype(int) * 100 + df["cal_month"].astype(int)

    stats["nonzero_rows"] = int(len(df))
    stats["est_treat_zones"] = int(df.loc[df["is_treated"] == 1, "zone_id"].nunique())
    stats["est_ctrl_zones"] = int(df.loc[df["is_treated"] == 0, "zone_id"].nunique())
    return df, stats


def extract_term_stats(res, term: str) -> dict[str, float]:
    """Extract beta, SE, 95% CI, p-value, and exp(beta)-1 metrics."""
    beta = float(res.params[term])
    se = float(res.std_errors[term])
    pval = float(res.pvalues[term])
    ci = res.conf_int(level=0.95).loc[term]
    ci_low = float(ci["lower"])
    ci_high = float(ci["upper"])
    return {
        "beta": beta,
        "se": se,
        "ci_low": ci_low,
        "ci_high": ci_high,
        "pval": pval,
        "pct": math.exp(beta) - 1.0,
        "pct_low": math.exp(ci_low) - 1.0,
        "pct_high": math.exp(ci_high) - 1.0,
    }


def fit_p1(df: pd.DataFrame) -> dict[str, object]:
    """Fit P1: zone x calendar-month FE + date FE, clustered by zone_id."""
    panel_df = df.set_index(["zone_cal_month", "pickup_date"])
    model = PanelOLS(
        panel_df["log_trips"],
        panel_df[["treat_later"]],
        entity_effects=True,
        time_effects=True,
    )
    res = model.fit(cov_type="clustered", clusters=panel_df["zone_id"])
    return {"nobs": int(res.nobs), **extract_term_stats(res, "treat_later")}


def fit_p2_stacked(df_placebo: pd.DataFrame, df_real: pd.DataFrame) -> dict[str, object]:
    """Fit stacked regression yielding P1-real minus P1-placebo with zone-clustered SE."""
    p0 = df_placebo[["zone_id", "zone_cal_month", "pickup_date", "log_trips", "treat_later"]].copy()
    p0["pair_id"] = 0
    p0["treat_later_real"] = 0

    p1 = df_real[["zone_id", "zone_cal_month", "pickup_date", "log_trips", "treat_later"]].copy()
    p1["pair_id"] = 1
    p1["treat_later_real"] = p1["treat_later"]

    stacked = pd.concat([p0, p1], ignore_index=True)
    stacked["entity_pair"] = stacked["pair_id"] * 1_000_000 + stacked["zone_cal_month"]
    stacked["date_pair"] = (
        stacked["pair_id"] * 100_000_000
        + stacked["pickup_date"].dt.strftime("%Y%m%d").astype(int)
    )

    panel_df = stacked.set_index(["entity_pair", "date_pair"])
    model = PanelOLS(
        panel_df["log_trips"],
        panel_df[["treat_later", "treat_later_real"]],
        entity_effects=True,
        time_effects=True,
    )
    res = model.fit(cov_type="clustered", clusters=panel_df["zone_id"])
    return {
        "nobs": int(res.nobs),
        "placebo_check": extract_term_stats(res, "treat_later"),
        **extract_term_stats(res, "treat_later_real"),
    }


def compute_monthly_gaps(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Compute monthly treated minus control mean log trips for 2023, 2024, 2025 (excl Jan 1-4)."""
    query = """
        WITH target_zones AS (
            SELECT LocationID AS zone_id, zone_group
            FROM stg_zones
            WHERE zone_group IN ('treated', 'control')
        ),
        daily AS (
            SELECT
                pu_zone_id AS zone_id,
                pu_group,
                pickup_date,
                EXTRACT(YEAR FROM pickup_date)::INT AS yr,
                EXTRACT(MONTH FROM pickup_date)::INT AS cal_month,
                SUM(trips_main) AS trips
            FROM mart_zone_hour
            WHERE service = 'fhvhv'
              AND EXTRACT(YEAR FROM pickup_date) IN (2023, 2024, 2025)
              AND NOT (EXTRACT(MONTH FROM pickup_date) = 1 AND EXTRACT(DAY FROM pickup_date) <= 4)
              AND (
                  pu_group = 'treated'
                  OR (pu_group = 'control' AND do_group NOT IN ('treated', 'excluded'))
              )
            GROUP BY 1, 2, 3, 4, 5
            HAVING SUM(trips_main) > 0
        ),
        grp_means AS (
            SELECT
                yr,
                cal_month,
                pu_group,
                AVG(LN(trips)) AS mean_log_trips
            FROM daily
            GROUP BY 1, 2, 3
        )
        SELECT
            t.yr,
            t.cal_month,
            t.mean_log_trips AS treated_mean_log,
            c.mean_log_trips AS control_mean_log,
            t.mean_log_trips - c.mean_log_trips AS gap_log
        FROM grp_means t
        JOIN grp_means c
          ON t.yr = c.yr
         AND t.cal_month = c.cal_month
        WHERE t.pu_group = 'treated'
          AND c.pu_group = 'control'
        ORDER BY t.yr, t.cal_month
    """
    return con.execute(query).fetchdf()


def plot_gap_by_year(gap_df: pd.DataFrame) -> None:
    """Plot monthly treated minus control mean log trips for 2023, 2024, and 2025."""
    fig, ax = plt.subplots(figsize=(10.5, 5.5), dpi=200)
    styles = {
        2023: ("#2ca02c", "o", "--", "2023 (pre-policy baseline)"),
        2024: ("#1f77b4", "s", "-", "2024 (pre-policy year)"),
        2025: ("#d62728", "^", "-", "2025 (policy live Jan 5)"),
    }

    for yr, (color, marker, ls, label) in styles.items():
        sub = gap_df.loc[gap_df["yr"] == yr].sort_values("cal_month")
        ax.plot(
            sub["cal_month"],
            sub["gap_log"],
            color=color,
            marker=marker,
            linestyle=ls,
            linewidth=2.0,
            markersize=6,
            label=label,
        )

    ax.set_xticks(range(1, 13))
    ax.set_xticklabels(MONTH_ABBR)
    ax.set_ylabel("Treated minus Control Mean log(Zone-Day Trips)", fontsize=10)
    ax.set_title(
        "Monthly HVFHV Log Trip Gap (Treated minus Control) by Year\n"
        "(Excludes Jan 1–4 in every year; zero-trip zone-days omitted)",
        fontsize=11.5,
        fontweight="bold",
        pad=10,
    )
    ax.grid(True, linestyle=":", alpha=0.55)
    ax.legend(loc="best", frameon=True, fontsize=9)

    PLOT_PATH.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(PLOT_PATH)
    plt.close(fig)


def apply_decision_rule(beta_placebo: float, beta_real: float) -> tuple[str, str]:
    """Evaluate fixed Step 5b decision rule."""
    abs_p = abs(beta_placebo)
    abs_r = abs(beta_real)
    if abs_p < 0.02:
        return (
            "|placebo| < 0.02",
            "Report P1-real with a caveat: the 2023->2024 placebo drift magnitude is below 0.02.",
        )
    if abs_p < abs_r:
        return (
            "0.02 <= |placebo| < |real|",
            "Report both P1-real and P2 (drift-adjusted): non-trivial 2023->2024 drift exists, "
            "smaller in magnitude than P1-real.",
        )
    return (
        "|placebo| >= |real|",
        "Effect cannot be identified: the 2023->2024 placebo drift magnitude is at least as large "
        "as the 2024->2025 P1-real differential.",
    )


def fmt_pct(val: float) -> str:
    """Format fractional change as signed percentage."""
    return f"{val * 100:+.2f}%"


def main() -> None:
    """Run P1-placebo, P1-real, and P2, plot gap_by_year.png, and write docs/preperiod_results.md."""
    if not DB_PATH.exists():
        print(f"ERROR: Missing {DB_PATH.as_posix()}", file=sys.stderr)
        sys.exit(1)

    con = duckdb.connect(str(DB_PATH), read_only=True)

    df_placebo, stats_placebo = load_pair_panel(con, 2023, 2024)
    df_real, stats_real = load_pair_panel(con, 2024, 2025)

    res_placebo = fit_p1(df_placebo)
    res_real = fit_p1(df_real)
    res_p2 = fit_p2_stacked(df_placebo, df_real)

    # Verify stacked P2 matches individual P1 point estimates
    expected_diff = res_real["beta"] - res_placebo["beta"]
    if abs(res_p2["beta"] - expected_diff) > 1e-8:
        print(
            f"ERROR: P2 stacked beta ({res_p2['beta']}) != P1-real - P1-placebo ({expected_diff})",
            file=sys.stderr,
        )
        sys.exit(1)

    rule_branch, rule_text = apply_decision_rule(res_placebo["beta"], res_real["beta"])
    gap_df = compute_monthly_gaps(con)
    plot_gap_by_year(gap_df)

    lines = [
        "# HVFHV 2023–2025 Pre-Period Drift Check Results (Step 5b)",
        "",
        "Source: `mart_zone_hour` (`service = 'fhvhv'`), aggregated to zone-day (`trips_main`), excluding January 1–4 in every year. Estimated with `linearmodels.PanelOLS` using `zone x calendar-month` FE and `date` FE, standard errors clustered by `zone_id`. All estimates reflect conditional relative differences without causal claims.",
        "",
        "## 1. Grid & Zero-Trip Diagnostics",
        "",
        "| Model | Window (Excl. Jan 1–4) | Completed Grid Rows | Zero-Trip Zone-Days Dropped (Treated / Control) | Log-Model Observations | Zones (Treated / Control) |",
        "|---|---|---:|---|---:|---|",
        f"| **P1-placebo** | `2023` vs `2024` | {stats_placebo['grid_rows']:,} | "
        f"{stats_placebo['zero_trip_rows']:,} ({stats_placebo['zero_treat_rows']:,} / {stats_placebo['zero_ctrl_rows']:,}) | "
        f"{stats_placebo['nonzero_rows']:,} | {stats_placebo['est_treat_zones']} / {stats_placebo['est_ctrl_zones']} |",
        f"| **P1-real** | `2024` vs `2025` | {stats_real['grid_rows']:,} | "
        f"{stats_real['zero_trip_rows']:,} ({stats_real['zero_treat_rows']:,} / {stats_real['zero_ctrl_rows']:,}) | "
        f"{stats_real['nonzero_rows']:,} | {stats_real['est_treat_zones']} / {stats_real['est_ctrl_zones']} |",
        f"| **P2 (stacked)** | `2023-2024` & `2024-2025` | {stats_placebo['grid_rows'] + stats_real['grid_rows']:,} | "
        f"{stats_placebo['zero_trip_rows'] + stats_real['zero_trip_rows']:,} | "
        f"{res_p2['nobs']:,} | {stats_real['est_treat_zones']} / {stats_real['est_ctrl_zones']} |",
        "",
        "## 2. P1 and P2 Regression Estimates",
        "",
        "| Model | Comparison | Beta | Clustered SE | 95% CI (Beta) | Percent Effect `exp(beta)-1` | 95% CI (%) | p-value | Observations |",
        "|---|---|---:|---:|---|---:|---|---:|---:|",
        f"| **P1-placebo** | `2023` vs `2024` (`later_year = 2024`) | {res_placebo['beta']:+.6f} | {res_placebo['se']:.6f} | "
        f"[{res_placebo['ci_low']:+.6f}, {res_placebo['ci_high']:+.6f}] | {fmt_pct(res_placebo['pct'])} | "
        f"[{fmt_pct(res_placebo['pct_low'])}, {fmt_pct(res_placebo['pct_high'])}] | {res_placebo['pval']:.4g} | {res_placebo['nobs']:,} |",
        f"| **P1-real** | `2024` vs `2025` (`later_year = 2025`) | {res_real['beta']:+.6f} | {res_real['se']:.6f} | "
        f"[{res_real['ci_low']:+.6f}, {res_real['ci_high']:+.6f}] | {fmt_pct(res_real['pct'])} | "
        f"[{fmt_pct(res_real['pct_low'])}, {fmt_pct(res_real['pct_high'])}] | {res_real['pval']:.4g} | {res_real['nobs']:,} |",
        f"| **P2 (stacked)** | `P1-real` minus `P1-placebo` | {res_p2['beta']:+.6f} | {res_p2['se']:.6f} | "
        f"[{res_p2['ci_low']:+.6f}, {res_p2['ci_high']:+.6f}] | {fmt_pct(res_p2['pct'])} | "
        f"[{fmt_pct(res_p2['pct_low'])}, {fmt_pct(res_p2['pct_high'])}] | {res_p2['pval']:.4g} | {res_p2['nobs']:,} |",
        "",
        "## 3. Fixed Pre-Registered Decision Rule Outcome",
        "",
        f"- `|beta_placebo| = {abs(res_placebo['beta']):.6f}`, `|beta_real| = {abs(res_real['beta']):.6f}`",
        f"- **Matched condition:** `{rule_branch}`",
        f"- **Conclusion:** {rule_text}",
        "",
        "## 4. Monthly Treated Minus Control Mean `log(trips)` Gap by Year",
        "",
        "Plot saved to `docs/gap_by_year.png` (excluding January 1–4 in every year; zero-trip zone-days omitted).",
        "",
        "| Month | 2023 Gap | 2024 Gap | 2025 Gap | 2024 - 2023 | 2025 - 2024 |",
        "|---|---:|---:|---:|---:|---:|",
    ]

    piv = gap_df.pivot(index="cal_month", columns="yr", values="gap_log")
    for m_idx in range(1, 13):
        g23 = float(piv.loc[m_idx, 2023])
        g24 = float(piv.loc[m_idx, 2024])
        g25 = float(piv.loc[m_idx, 2025])
        lines.append(
            f"| `{MONTH_ABBR[m_idx - 1]}` | {g23:+.6f} | {g24:+.6f} | {g25:+.6f} | "
            f"{g24 - g23:+.6f} | {g25 - g24:+.6f} |"
        )

    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {RESULTS_PATH.as_posix()} and {PLOT_PATH.as_posix()}")


if __name__ == "__main__":
    main()
