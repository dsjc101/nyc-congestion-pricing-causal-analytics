"""Estimate Step 5c zone-day outcome regressions (speed, driver pay, tip rate) on HVFHV 2023-2025."""

from __future__ import annotations

import argparse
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
RESULTS_PATH = Path("docs/outcome_results.md")
PLOT_PATH = Path("docs/outcome_gaps.png")
MONTH_ABBR = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

OUTCOMES = [
    {
        "id": "O1",
        "name": "Log Speed",
        "short_label": "O1: Log Speed [log(mph)]",
        "unit": "log",
        "denom_col": "sum_trip_seconds",
        "num_col": "sum_trip_miles",
        "require_pos_num": True,
        "note": "Measured only on Uber/Lyft HVFHV trips picked up in these zones.",
    },
    {
        "id": "O2",
        "name": "Log Driver Pay per Trip Hour",
        "short_label": "O2: Log Driver Pay / Trip Hour [log($/hr)]",
        "unit": "log",
        "denom_col": "sum_trip_seconds",
        "num_col": "sum_driver_pay",
        "require_pos_num": True,
        "note": "Driver pay is per trip hour (on-trip time) and excludes waiting time.",
    },
    {
        "id": "O3",
        "name": "Tip Rate (levels, percentage points)",
        "short_label": "O3: Tip Rate (percentage points)",
        "unit": "pp",
        "denom_col": "sum_base_fare",
        "num_col": "sum_tips",
        "require_pos_num": False,
        "note": "sum_tips / sum_base_fare estimated in levels and reported in percentage points (100 x beta).",
    },
]


def load_pair_raw_panel(
    con: duckdb.DuckDBPyConnection,
    early_year: int,
    later_year: int,
    month_filter: int | None = None,
) -> pd.DataFrame:
    """Build balanced two-year zone-day grid excluding Jan 1-4 in both years."""
    cal_month_clause = f"AND EXTRACT(MONTH FROM d) = {month_filter}" if month_filter is not None else ""
    obs_month_clause = f"AND EXTRACT(MONTH FROM pickup_date) = {month_filter}" if month_filter is not None else ""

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
                EXTRACT(MONTH FROM d)::INT AS cal_month
            FROM generate_series(DATE '{early_year}-01-01', DATE '{later_year}-12-31', INTERVAL 1 DAY) AS t(d)
            WHERE NOT (EXTRACT(MONTH FROM d) = 1 AND EXTRACT(DAY FROM d) <= 4)
              {cal_month_clause}
        ),
        observed AS (
            SELECT
                pu_zone_id AS zone_id,
                pickup_date,
                SUM(money_trips) AS money_trips,
                SUM(sum_trip_miles) AS sum_trip_miles,
                SUM(sum_trip_seconds) AS sum_trip_seconds,
                SUM(sum_driver_pay) AS sum_driver_pay,
                SUM(sum_tips) AS sum_tips,
                SUM(sum_base_fare) AS sum_base_fare
            FROM mart_zone_hour
            WHERE service = 'fhvhv'
              AND EXTRACT(YEAR FROM pickup_date) IN ({early_year}, {later_year})
              AND NOT (EXTRACT(MONTH FROM pickup_date) = 1 AND EXTRACT(DAY FROM pickup_date) <= 4)
              {obs_month_clause}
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
                COALESCE(o.money_trips, 0) AS money_trips,
                COALESCE(o.sum_trip_miles, 0.0) AS sum_trip_miles,
                COALESCE(o.sum_trip_seconds, 0) AS sum_trip_seconds,
                COALESCE(o.sum_driver_pay, 0.0) AS sum_driver_pay,
                COALESCE(o.sum_tips, 0.0) AS sum_tips,
                COALESCE(o.sum_base_fare, 0.0) AS sum_base_fare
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
    df["pickup_date"] = pd.to_datetime(df["pickup_date"])
    df["treat_later"] = df["is_treated"] * df["later_year_flag"]
    df["zone_cal_month"] = df["zone_id"].astype(int) * 100 + df["cal_month"].astype(int)
    return df


def prepare_outcome_df(raw_df: pd.DataFrame, spec: dict[str, object]) -> tuple[pd.DataFrame, dict[str, int]]:
    """Filter zero-denominator and non-positive log-argument cells, compute outcome y."""
    denom_col = str(spec["denom_col"])
    num_col = str(spec["num_col"])
    require_pos_num = bool(spec["require_pos_num"])

    zero_denom_mask = raw_df[denom_col].isna() | (raw_df[denom_col] <= 0)
    if require_pos_num:
        nonpos_num_mask = (~zero_denom_mask) & (raw_df[num_col].isna() | (raw_df[num_col] <= 0))
    else:
        nonpos_num_mask = pd.Series(False, index=raw_df.index)

    drop_mask = zero_denom_mask | nonpos_num_mask
    is_treat = raw_df["is_treated"] == 1

    stats = {
        "grid_rows": int(len(raw_df)),
        "zero_denom_rows": int(zero_denom_mask.sum()),
        "zero_denom_treat": int((zero_denom_mask & is_treat).sum()),
        "zero_denom_ctrl": int((zero_denom_mask & ~is_treat).sum()),
        "nonpos_num_rows": int(nonpos_num_mask.sum()),
        "nonpos_num_treat": int((nonpos_num_mask & is_treat).sum()),
        "nonpos_num_ctrl": int((nonpos_num_mask & ~is_treat).sum()),
        "dropped_total": int(drop_mask.sum()),
    }

    df = raw_df.loc[~drop_mask].copy()
    if (df["money_trips"] <= 0).any():
        raise ValueError(f"Non-positive money_trips encountered after filtering for {spec['id']}")

    if spec["id"] == "O1":
        df["y"] = np.log(df["sum_trip_miles"].astype(float) / (df["sum_trip_seconds"].astype(float) / 3600.0))
    elif spec["id"] == "O2":
        df["y"] = np.log(df["sum_driver_pay"].astype(float) / (df["sum_trip_seconds"].astype(float) / 3600.0))
    elif spec["id"] == "O3":
        df["y"] = df["sum_tips"].astype(float) / df["sum_base_fare"].astype(float)
    else:
        raise ValueError(f"Unknown outcome id: {spec['id']}")

    stats["kept_rows"] = int(len(df))
    stats["est_treat_zones"] = int(df.loc[df["is_treated"] == 1, "zone_id"].nunique())
    stats["est_ctrl_zones"] = int(df.loc[df["is_treated"] == 0, "zone_id"].nunique())
    return df, stats


def extract_term_stats(res, term: str, unit: str) -> dict[str, float]:
    """Extract beta, SE, 95% CI, p-value, and transformed effect metrics."""
    beta = float(res.params[term])
    se = float(res.std_errors[term])
    pval = float(res.pvalues[term])
    ci = res.conf_int(level=0.95).loc[term]
    ci_low = float(ci["lower"])
    ci_high = float(ci["upper"])

    out = {
        "beta": beta,
        "se": se,
        "ci_low": ci_low,
        "ci_high": ci_high,
        "pval": pval,
    }
    if unit == "log":
        out["pct"] = math.exp(beta) - 1.0
        out["pct_low"] = math.exp(ci_low) - 1.0
        out["pct_high"] = math.exp(ci_high) - 1.0
    else:
        out["pp"] = beta * 100.0
        out["pp_se"] = se * 100.0
        out["pp_low"] = ci_low * 100.0
        out["pp_high"] = ci_high * 100.0
    return out


def fit_p1(df: pd.DataFrame, unit: str, weighted: bool = False) -> dict[str, object]:
    """Fit P1: zone x calendar-month FE + date FE, clustered by zone_id."""
    panel_df = df.set_index(["zone_cal_month", "pickup_date"])
    w = None
    if weighted:
        w = pd.Series(panel_df["money_trips"].to_numpy(dtype=float), index=panel_df.index, name="weight")
    model = PanelOLS(
        panel_df["y"],
        panel_df[["treat_later"]],
        entity_effects=True,
        time_effects=True,
        weights=w,
    )
    res = model.fit(cov_type="clustered", clusters=panel_df["zone_id"])
    return {"nobs": int(res.nobs), **extract_term_stats(res, "treat_later", unit)}


def fit_p2_stacked(
    df_placebo: pd.DataFrame,
    df_real: pd.DataFrame,
    unit: str,
    weighted: bool = False,
) -> dict[str, object]:
    """Fit stacked regression yielding P1-real minus P1-placebo with zone-clustered SE."""
    cols = ["zone_id", "zone_cal_month", "pickup_date", "y", "treat_later", "money_trips"]
    p0 = df_placebo[cols].copy()
    p0["pair_id"] = 0
    p0["treat_later_real"] = 0

    p1 = df_real[cols].copy()
    p1["pair_id"] = 1
    p1["treat_later_real"] = p1["treat_later"]

    stacked = pd.concat([p0, p1], ignore_index=True)
    stacked["entity_pair"] = stacked["pair_id"] * 1_000_000 + stacked["zone_cal_month"]
    stacked["date_pair"] = (
        stacked["pair_id"] * 100_000_000
        + stacked["pickup_date"].dt.strftime("%Y%m%d").astype(int)
    )

    panel_df = stacked.set_index(["entity_pair", "date_pair"])
    w = None
    if weighted:
        w = pd.Series(panel_df["money_trips"].to_numpy(dtype=float), index=panel_df.index, name="weight")
    model = PanelOLS(
        panel_df["y"],
        panel_df[["treat_later", "treat_later_real"]],
        entity_effects=True,
        time_effects=True,
        weights=w,
    )
    res = model.fit(cov_type="clustered", clusters=panel_df["zone_id"])
    return {
        "nobs": int(res.nobs),
        "placebo_check": extract_term_stats(res, "treat_later", unit),
        **extract_term_stats(res, "treat_later_real", unit),
    }


def run_outcome_suite(
    raw_placebo: pd.DataFrame,
    raw_real: pd.DataFrame,
    spec: dict[str, object],
) -> dict[str, object]:
    """Prepare samples and estimate unweighted and money_trips-weighted P1/P2 for one outcome."""
    unit = str(spec["unit"])
    df_placebo, stats_placebo = prepare_outcome_df(raw_placebo, spec)
    df_real, stats_real = prepare_outcome_df(raw_real, spec)

    runs = {}
    for scheme, weighted in [("unweighted", False), ("weighted", True)]:
        res_p1_placebo = fit_p1(df_placebo, unit=unit, weighted=weighted)
        res_p1_real = fit_p1(df_real, unit=unit, weighted=weighted)
        res_p2 = fit_p2_stacked(df_placebo, df_real, unit=unit, weighted=weighted)

        expected_diff = res_p1_real["beta"] - res_p1_placebo["beta"]
        if abs(res_p2["beta"] - expected_diff) > 1e-8:
            raise RuntimeError(
                f"{spec['id']} ({scheme}): P2 stacked beta ({res_p2['beta']}) != "
                f"P1-real - P1-placebo ({expected_diff})"
            )

        runs[scheme] = {
            "P1-placebo": res_p1_placebo,
            "P1-real": res_p1_real,
            "P2": res_p2,
        }

    return {
        "spec": spec,
        "stats_placebo": stats_placebo,
        "stats_real": stats_real,
        "runs": runs,
    }


def compute_monthly_outcome_gaps(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Compute monthly treated minus control mean outcomes for 2023, 2024, 2025 (excl Jan 1-4)."""
    query = """
        WITH daily AS (
            SELECT
                pu_zone_id AS zone_id,
                pu_group,
                pickup_date,
                EXTRACT(YEAR FROM pickup_date)::INT AS yr,
                EXTRACT(MONTH FROM pickup_date)::INT AS cal_month,
                SUM(sum_trip_miles) AS sum_trip_miles,
                SUM(sum_trip_seconds) AS sum_trip_seconds,
                SUM(sum_driver_pay) AS sum_driver_pay,
                SUM(sum_tips) AS sum_tips,
                SUM(sum_base_fare) AS sum_base_fare
            FROM mart_zone_hour
            WHERE service = 'fhvhv'
              AND EXTRACT(YEAR FROM pickup_date) IN (2023, 2024, 2025)
              AND NOT (EXTRACT(MONTH FROM pickup_date) = 1 AND EXTRACT(DAY FROM pickup_date) <= 4)
              AND (
                  pu_group = 'treated'
                  OR (pu_group = 'control' AND do_group NOT IN ('treated', 'excluded'))
              )
            GROUP BY 1, 2, 3, 4, 5
        ),
        metrics AS (
            SELECT
                yr,
                cal_month,
                pu_group,
                CASE
                    WHEN sum_trip_seconds > 0 AND sum_trip_miles > 0
                    THEN LN(sum_trip_miles / (sum_trip_seconds / 3600.0))
                END AS o1_log_speed,
                CASE
                    WHEN sum_trip_seconds > 0 AND sum_driver_pay > 0
                    THEN LN(sum_driver_pay / (sum_trip_seconds / 3600.0))
                END AS o2_log_pay,
                CASE
                    WHEN sum_base_fare > 0
                    THEN (sum_tips / sum_base_fare) * 100.0
                END AS o3_tip_rate_pp
            FROM daily
        ),
        grp AS (
            SELECT
                yr,
                cal_month,
                pu_group,
                AVG(o1_log_speed) AS mean_o1,
                AVG(o2_log_pay) AS mean_o2,
                AVG(o3_tip_rate_pp) AS mean_o3
            FROM metrics
            GROUP BY 1, 2, 3
        )
        SELECT
            t.yr,
            t.cal_month,
            t.mean_o1 - c.mean_o1 AS gap_o1,
            t.mean_o2 - c.mean_o2 AS gap_o2,
            t.mean_o3 - c.mean_o3 AS gap_o3
        FROM grp t
        JOIN grp c
          ON t.yr = c.yr
         AND t.cal_month = c.cal_month
        WHERE t.pu_group = 'treated'
          AND c.pu_group = 'control'
        ORDER BY t.yr, t.cal_month
    """
    return con.execute(query).fetchdf()


def plot_outcome_gaps(gap_df: pd.DataFrame) -> None:
    """Plot 3-panel monthly treated minus control outcome gaps by year to docs/outcome_gaps.png."""
    fig, axes = plt.subplots(3, 1, figsize=(10.5, 11.2), dpi=200, sharex=True)
    styles = {
        2023: ("#2ca02c", "o", "--", "2023 (pre-policy baseline)"),
        2024: ("#1f77b4", "s", "-", "2024 (pre-policy year)"),
        2025: ("#d62728", "^", "-", "2025 (policy live Jan 5)"),
    }
    panels = [
        ("gap_o1", "O1: Log Speed [log(mph)]", "Treated - Control Mean log(Speed)"),
        ("gap_o2", "O2: Log Driver Pay per Trip Hour [log($/hr)]", "Treated - Control Mean log(Pay/Hr)"),
        ("gap_o3", "O3: Tip Rate (percentage points)", "Treated - Control Mean Tip Rate (pp)"),
    ]

    for ax, (col, title, ylabel) in zip(axes, panels):
        for yr, (color, marker, ls, label) in styles.items():
            sub = gap_df.loc[gap_df["yr"] == yr].sort_values("cal_month")
            ax.plot(
                sub["cal_month"],
                sub[col],
                color=color,
                marker=marker,
                linestyle=ls,
                linewidth=2.0,
                markersize=5.5,
                label=label,
            )
        ax.set_title(title, fontsize=11, fontweight="bold", loc="left", pad=6)
        ax.set_ylabel(ylabel, fontsize=9.5)
        ax.grid(True, linestyle=":", alpha=0.55)

    axes[0].legend(loc="best", frameon=True, fontsize=9, ncol=3)
    axes[-1].set_xticks(range(1, 13))
    axes[-1].set_xticklabels(MONTH_ABBR)

    fig.suptitle(
        "Monthly HVFHV Outcome Gaps (Treated minus Control) by Year\n"
        "(Excludes Jan 1–4 in every year; zero-denominator / non-positive cells omitted)",
        fontsize=12,
        fontweight="bold",
        y=0.985,
    )
    PLOT_PATH.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout(rect=[0, 0, 1, 0.96])
    fig.savefig(PLOT_PATH)
    plt.close(fig)


def fmt_pct(val: float) -> str:
    """Format fractional change as signed percentage."""
    return f"{val * 100:+.2f}%"


def format_log_row(model_label: str, comp_label: str, rec: dict[str, object]) -> str:
    """Format one markdown table row for a log-scale outcome."""
    return (
        f"| **{model_label}** | {comp_label} | {rec['beta']:+.6f} | {rec['se']:.6f} | "
        f"[{rec['ci_low']:+.6f}, {rec['ci_high']:+.6f}] | {fmt_pct(rec['pct'])} | "
        f"[{fmt_pct(rec['pct_low'])}, {fmt_pct(rec['pct_high'])}] | {rec['pval']:.4g} | {rec['nobs']:,} |"
    )


def format_pp_row(model_label: str, comp_label: str, rec: dict[str, object]) -> str:
    """Format one markdown table row for tip rate in percentage points."""
    return (
        f"| **{model_label}** | {comp_label} | {rec['pp']:+.4f} pp | {rec['pp_se']:.4f} pp | "
        f"[{rec['pp_low']:+.4f}, {rec['pp_high']:+.4f}] pp | {rec['pval']:.4g} | {rec['nobs']:,} |"
    )


def write_results_markdown(all_results: list[dict[str, object]], gap_df: pd.DataFrame) -> None:
    """Write docs/outcome_results.md with diagnostics, headline P2 and P1 tables, robustness, and gaps."""
    lines = [
        "# HVFHV Zone-Day Outcome Results: Speed, Driver Pay, and Tip Rate (Step 5c)",
        "",
        "Source: `mart_zone_hour` (`service = 'fhvhv'`), aggregated to zone-day on the Step 5b treated (`38` zones) and control (`191` zones) samples, excluding January 1–4 in every year. Estimated with `linearmodels.PanelOLS` using `zone x calendar-month` FE and `date` FE for `P1`, `(zone x calendar-month x pair)` FE and `(date x pair)` FE for `P2`, and standard errors clustered by `zone_id`. **P2 (drift-adjusted stacked difference `P1-real - P1-placebo`) is the headline estimate for every outcome.** All estimates describe conditional relative differences and do not establish causal claims.",
        "",
        "Important measurement notes:",
        "- **Speed (O1):** Measured only on Uber/Lyft (`fhvhv`) trips picked up in these zones (`sum_trip_miles / (sum_trip_seconds / 3600)`).",
        "- **Driver pay (O2):** Driver pay is per **trip hour** (on-trip duration `sum_trip_seconds / 3600`) and **excludes waiting time**.",
        "- **Tip rate (O3):** `sum_tips / sum_base_fare`, estimated in levels and reported in **percentage points (pp)**.",
        "",
        "## 1. Headline P2 Summary (Unweighted & `money_trips`-Weighted)",
        "",
        "| Outcome | Weighting | Headline P2 Estimate | Clustered SE | 95% CI | Transformed / Unit | p-value | Observations |",
        "|---|---|---:|---:|---|---|---:|---:|",
    ]

    for item in all_results:
        spec = item["spec"]
        for scheme, wlabel in [("unweighted", "Unweighted (headline)"), ("weighted", "`money_trips`-weighted")]:
            p2 = item["runs"][scheme]["P2"]
            if spec["unit"] == "log":
                lines.append(
                    f"| **{spec['id']} ({spec['name']})** | {wlabel} | {p2['beta']:+.6f} | {p2['se']:.6f} | "
                    f"[{p2['ci_low']:+.6f}, {p2['ci_high']:+.6f}] | {fmt_pct(p2['pct'])} "
                    f"[{fmt_pct(p2['pct_low'])}, {fmt_pct(p2['pct_high'])}] | {p2['pval']:.4g} | {p2['nobs']:,} |"
                )
            else:
                lines.append(
                    f"| **{spec['id']} ({spec['name']})** | {wlabel} | {p2['pp']:+.4f} pp | {p2['pp_se']:.4f} pp | "
                    f"[{p2['pp_low']:+.4f}, {p2['pp_high']:+.4f}] pp | levels (pp) | {p2['pval']:.4g} | {p2['nobs']:,} |"
                )

    lines.extend(
        [
            "",
            "## 2. Cells Dropped for Zero Denominators and Non-Positive Log Numerators",
            "",
            "Balanced `(zone x date)` grids contain `165,567` cells per two-year pair (`229` zones x `723` days excluding Jan 1–4) and `331,134` cells in stacked `P2`.",
            "",
            "| Outcome | Pair | Completed Grid Rows | Zero-Denominator Cells Dropped (Treated / Control) | Non-Positive Log-Numerator Cells Dropped (Treated / Control) | Total Dropped | Kept Observations | Zones (Treated / Control) |",
            "|---|---|---:|---|---|---:|---:|---|",
        ]
    )

    for item in all_results:
        spec = item["spec"]
        sp = item["stats_placebo"]
        sr = item["stats_real"]
        for pair_label, st in [("P1-placebo (2023 vs 2024)", sp), ("P1-real (2024 vs 2025)", sr)]:
            lines.append(
                f"| **{spec['id']}** | {pair_label} | {st['grid_rows']:,} | "
                f"{st['zero_denom_rows']:,} ({st['zero_denom_treat']:,} / {st['zero_denom_ctrl']:,}) | "
                f"{st['nonpos_num_rows']:,} ({st['nonpos_num_treat']:,} / {st['nonpos_num_ctrl']:,}) | "
                f"{st['dropped_total']:,} | {st['kept_rows']:,} | {st['est_treat_zones']} / {st['est_ctrl_zones']} |"
            )
        lines.append(
            f"| **{spec['id']}** | P2 (stacked) | {sp['grid_rows'] + sr['grid_rows']:,} | "
            f"{sp['zero_denom_rows'] + sr['zero_denom_rows']:,} "
            f"({sp['zero_denom_treat'] + sr['zero_denom_treat']:,} / {sp['zero_denom_ctrl'] + sr['zero_denom_ctrl']:,}) | "
            f"{sp['nonpos_num_rows'] + sr['nonpos_num_rows']:,} "
            f"({sp['nonpos_num_treat'] + sr['nonpos_num_treat']:,} / {sp['nonpos_num_ctrl'] + sr['nonpos_num_ctrl']:,}) | "
            f"{sp['dropped_total'] + sr['dropped_total']:,} | {sp['kept_rows'] + sr['kept_rows']:,} | "
            f"{sr['est_treat_zones']} / {sr['est_ctrl_zones']} |"
        )

    lines.extend(["", "## 3. Full Estimates by Outcome (P1-placebo, P1-real, Headline P2)"])

    for item in all_results:
        spec = item["spec"]
        lines.extend(
            [
                "",
                f"### {spec['id']}: {spec['name']}",
                f"*{spec['note']}*",
            ]
        )
        for scheme, heading in [
            ("unweighted", "Unweighted (Baseline)"),
            ("weighted", "Robustness: Weighted by `money_trips`"),
        ]:
            runs = item["runs"][scheme]
            lines.extend(["", f"**{heading}**", ""])
            if spec["unit"] == "log":
                lines.extend(
                    [
                        "| Model | Comparison | Beta | Clustered SE | 95% CI (Beta) | Percent `exp(beta)-1` | 95% CI (%) | p-value | Observations |",
                        "|---|---|---:|---:|---|---:|---|---:|---:|",
                        format_log_row("P1-placebo", "`2023` vs `2024` (`later_year = 2024`)", runs["P1-placebo"]),
                        format_log_row("P1-real", "`2024` vs `2025` (`later_year = 2025`)", runs["P1-real"]),
                        format_log_row("P2 (headline)", "`P1-real` minus `P1-placebo`", runs["P2"]),
                    ]
                )
            else:
                lines.extend(
                    [
                        "| Model | Comparison | Estimate (pp) | Clustered SE (pp) | 95% CI (pp) | p-value | Observations |",
                        "|---|---|---:|---:|---|---:|---:|",
                        format_pp_row("P1-placebo", "`2023` vs `2024` (`later_year = 2024`)", runs["P1-placebo"]),
                        format_pp_row("P1-real", "`2024` vs `2025` (`later_year = 2025`)", runs["P1-real"]),
                        format_pp_row("P2 (headline)", "`P1-real` minus `P1-placebo`", runs["P2"]),
                    ]
                )

    lines.extend(
        [
            "",
            "## 4. Monthly Treated Minus Control Outcome Gaps by Year",
            "",
            "Plot saved to `docs/outcome_gaps.png` (excluding January 1–4 in every year; zero-denominator / non-positive log cells omitted).",
            "",
            "| Month | O1 Gap 2023 | O1 Gap 2024 | O1 Gap 2025 | O2 Gap 2023 | O2 Gap 2024 | O2 Gap 2025 | O3 Gap 2023 (pp) | O3 Gap 2024 (pp) | O3 Gap 2025 (pp) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )

    piv1 = gap_df.pivot(index="cal_month", columns="yr", values="gap_o1")
    piv2 = gap_df.pivot(index="cal_month", columns="yr", values="gap_o2")
    piv3 = gap_df.pivot(index="cal_month", columns="yr", values="gap_o3")
    for m_idx in range(1, 13):
        lines.append(
            f"| `{MONTH_ABBR[m_idx - 1]}` | "
            f"{float(piv1.loc[m_idx, 2023]):+.6f} | {float(piv1.loc[m_idx, 2024]):+.6f} | {float(piv1.loc[m_idx, 2025]):+.6f} | "
            f"{float(piv2.loc[m_idx, 2023]):+.6f} | {float(piv2.loc[m_idx, 2024]):+.6f} | {float(piv2.loc[m_idx, 2025]):+.6f} | "
            f"{float(piv3.loc[m_idx, 2023]):+.4f} | {float(piv3.loc[m_idx, 2024]):+.4f} | {float(piv3.loc[m_idx, 2025]):+.4f} |"
        )

    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    """Run Step 5c HVFHV outcome models (or single-month smoke test with --test-month)."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--test-month",
        type=int,
        default=None,
        help="Optional calendar month (1-12) to run a one-month smoke test without writing docs/.",
    )
    args = parser.parse_args()

    if not DB_PATH.exists():
        print(f"ERROR: Missing {DB_PATH.as_posix()}", file=sys.stderr)
        sys.exit(1)

    con = duckdb.connect(str(DB_PATH), read_only=True)
    raw_placebo = load_pair_raw_panel(con, 2023, 2024, month_filter=args.test_month)
    raw_real = load_pair_raw_panel(con, 2024, 2025, month_filter=args.test_month)

    all_results = [run_outcome_suite(raw_placebo, raw_real, spec) for spec in OUTCOMES]

    if args.test_month is not None:
        print(f"Smoke test passed for calendar month {args.test_month}:")
        for item in all_results:
            spec = item["spec"]
            p2 = item["runs"]["unweighted"]["P2"]
            p2_w = item["runs"]["weighted"]["P2"]
            print(
                f"  {spec['id']}: P2 unweighted beta={p2['beta']:+.6f} (p={p2['pval']:.4g}, n={p2['nobs']:,}); "
                f"weighted beta={p2_w['beta']:+.6f} (p={p2_w['pval']:.4g})"
            )
        return

    gap_df = compute_monthly_outcome_gaps(con)
    plot_outcome_gaps(gap_df)
    write_results_markdown(all_results, gap_df)
    print(f"Wrote {RESULTS_PATH.as_posix()} and {PLOT_PATH.as_posix()}")


if __name__ == "__main__":
    main()
