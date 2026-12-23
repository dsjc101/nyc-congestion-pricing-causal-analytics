"""Estimate Difference-in-Differences models on HVFHV zone-day trip counts."""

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
RESULTS_PATH = Path("docs/did_results.md")
PLOT_PATH = Path("docs/event_study.png")

POLICY_DATE = "2025-01-05"
PLACEBO_DATE = "2024-07-01"
EVENT_MONTHS = [f"{y}-{m:02d}" for y in (2024, 2025) for m in range(1, 13)]
REF_MONTH = "2024-12"


def load_zone_day_panel(
    con: duckdb.DuckDBPyConnection,
    treat_group: str,
    outcome_col: str = "trips_main",
    start_date: str = "2024-01-01",
    end_date: str = "2025-12-31",
    extra_date_filter: str = "TRUE",
) -> tuple[pd.DataFrame, dict[str, int]]:
    """Build completed zone-by-date grid from mart_zone_hour, report zeros, and drop zero-trip rows."""
    query = f"""
        WITH target_zones AS (
            SELECT
                LocationID AS zone_id,
                zone_group
            FROM stg_zones
            WHERE zone_group IN ('{treat_group}', 'control')
        ),
        calendar AS (
            SELECT CAST(d AS DATE) AS pickup_date
            FROM generate_series(DATE '{start_date}', DATE '{end_date}', INTERVAL 1 DAY) AS t(d)
            WHERE {extra_date_filter}
        ),
        observed AS (
            SELECT
                pu_zone_id AS zone_id,
                pickup_date,
                SUM({outcome_col}) AS trips
            FROM mart_zone_hour
            WHERE service = 'fhvhv'
              AND pickup_date BETWEEN DATE '{start_date}' AND DATE '{end_date}'
              AND (
                  pu_group = '{treat_group}'
                  OR (pu_group = 'control' AND do_group NOT IN ('treated', 'excluded'))
              )
            GROUP BY 1, 2
        ),
        grid AS (
            SELECT
                z.zone_id,
                z.zone_group,
                CASE WHEN z.zone_group = '{treat_group}' THEN 1 ELSE 0 END AS is_treated,
                c.pickup_date,
                strftime(c.pickup_date, '%Y-%m') AS year_month,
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
    stats["nonzero_rows"] = int(len(df))
    stats["est_treat_zones"] = int(df.loc[df["is_treated"] == 1, "zone_id"].nunique())
    stats["est_ctrl_zones"] = int(df.loc[df["is_treated"] == 0, "zone_id"].nunique())
    return df, stats


def fit_twfe_did(
    df: pd.DataFrame,
    exog_cols: list[str],
    weights: pd.Series | None = None,
):
    """Fit two-way fixed-effects PanelOLS with zone-clustered standard errors."""
    panel_df = df.set_index(["zone_id", "pickup_date"])
    y = panel_df["log_trips"]
    x = panel_df[exog_cols]
    w = None
    if weights is not None:
        w = pd.Series(weights.to_numpy(dtype=float), index=panel_df.index, name="weight")
    model = PanelOLS(y, x, entity_effects=True, time_effects=True, weights=w)
    return model.fit(cov_type="clustered", cluster_entity=True)


def extract_term_stats(res, term: str) -> dict[str, float]:
    """Extract beta, SE, 95% CI, p-value, and exp(beta)-1 metrics for one term."""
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


def run_single_did(
    con: duckdb.DuckDBPyConnection,
    spec_id: str,
    label: str,
    treat_group: str,
    outcome_col: str,
    start_date: str,
    end_date: str,
    cutoff_date: str,
    extra_date_filter: str = "TRUE",
    zone_weights: pd.Series | None = None,
) -> dict[str, object]:
    """Prepare panel, estimate single-indicator TWFE DiD, and return summary record."""
    df, stats = load_zone_day_panel(
        con,
        treat_group=treat_group,
        outcome_col=outcome_col,
        start_date=start_date,
        end_date=end_date,
        extra_date_filter=extra_date_filter,
    )
    df["post"] = (df["pickup_date"] >= pd.Timestamp(cutoff_date)).astype(int)
    df["treat_post"] = df["is_treated"] * df["post"]

    w = df["zone_id"].map(zone_weights) if zone_weights is not None else None
    if w is not None and (w.isna().any() or (w <= 0).any()):
        raise ValueError(f"Invalid weights encountered in {spec_id}")

    res = fit_twfe_did(df, ["treat_post"], weights=w)
    metrics = extract_term_stats(res, "treat_post")
    return {
        "spec_id": spec_id,
        "label": label,
        "treat_group": treat_group,
        "stats": stats,
        "nobs": int(res.nobs),
        "r2_within": float(res.rsquared_within),
        **metrics,
    }


def run_event_study(con: duckdb.DuckDBPyConnection) -> tuple[dict[str, object], list[dict[str, object]]]:
    """Estimate M2 monthly event study (ref=2024-12, excluding 2025-01-01..04) + 2024 Wald test."""
    df, stats = load_zone_day_panel(
        con,
        treat_group="treated",
        outcome_col="trips_main",
        start_date="2024-01-01",
        end_date="2025-12-31",
        extra_date_filter="NOT (pickup_date BETWEEN DATE '2025-01-01' AND DATE '2025-01-04')",
    )

    exog_cols: list[str] = []
    month_to_col: dict[str, str] = {}
    for m in EVENT_MONTHS:
        if m == REF_MONTH:
            continue
        col = f"treat_{m.replace('-', '_')}"
        df[col] = ((df["is_treated"] == 1) & (df["year_month"] == m)).astype(int)
        exog_cols.append(col)
        month_to_col[m] = col

    res = fit_twfe_did(df, exog_cols)

    pre_cols = [month_to_col[m] for m in EVENT_MONTHS if m.startswith("2024-") and m != REF_MONTH]
    wald = res.wald_test(formula=[f"{col} = 0" for col in pre_cols])

    monthly_results: list[dict[str, object]] = []
    for m in EVENT_MONTHS:
        if m == REF_MONTH:
            monthly_results.append(
                {
                    "month": m,
                    "beta": 0.0,
                    "se": 0.0,
                    "ci_low": 0.0,
                    "ci_high": 0.0,
                    "pval": float("nan"),
                    "pct": 0.0,
                    "pct_low": 0.0,
                    "pct_high": 0.0,
                    "is_ref": True,
                }
            )
        else:
            metrics = extract_term_stats(res, month_to_col[m])
            monthly_results.append({"month": m, "is_ref": False, **metrics})

    summary = {
        "stats": stats,
        "nobs": int(res.nobs),
        "r2_within": float(res.rsquared_within),
        "wald_stat": float(wald.stat),
        "wald_df": int(wald.df),
        "wald_pval": float(wald.pval),
    }
    return summary, monthly_results


def plot_event_study(summary: dict[str, object], monthly_results: list[dict[str, object]]) -> None:
    """Plot monthly event-study coefficients and 95% confidence intervals to docs/event_study.png."""
    months = [r["month"] for r in monthly_results]
    betas = [float(r["beta"]) for r in monthly_results]
    yerr_low = [float(r["beta"]) - float(r["ci_low"]) for r in monthly_results]
    yerr_high = [float(r["ci_high"]) - float(r["beta"]) for r in monthly_results]

    x = np.arange(len(months))
    fig, ax = plt.subplots(figsize=(12, 5.8), dpi=200)

    ax.axhline(0.0, color="#444444", linestyle="--", linewidth=1.0, zorder=1)
    ref_idx = months.index(REF_MONTH)
    ax.axvline(ref_idx + 0.5, color="#b22222", linestyle="--", linewidth=1.2, zorder=1)

    pre_idx = [i for i, m in enumerate(months) if m < "2025-01" and m != REF_MONTH]
    post_idx = [i for i, m in enumerate(months) if m >= "2025-01"]

    ax.errorbar(
        [x[i] for i in pre_idx],
        [betas[i] for i in pre_idx],
        yerr=[[yerr_low[i] for i in pre_idx], [yerr_high[i] for i in pre_idx]],
        fmt="o",
        color="#1f77b4",
        ecolor="#1f77b4",
        capsize=3,
        markersize=5,
        label="Pre-period (2024-01..2024-11)",
        zorder=3,
    )
    ax.scatter(
        [x[ref_idx]],
        [0.0],
        color="#111111",
        s=45,
        zorder=4,
        label="Reference month (2024-12 = 0)",
    )
    ax.errorbar(
        [x[i] for i in post_idx],
        [betas[i] for i in post_idx],
        yerr=[[yerr_low[i] for i in post_idx], [yerr_high[i] for i in post_idx]],
        fmt="o",
        color="#d62728",
        ecolor="#d62728",
        capsize=3,
        markersize=5,
        label="Post-period (2025-01..2025-12; 2025-01-01..04 excluded)",
        zorder=3,
    )

    ax.set_xticks(x)
    ax.set_xticklabels(months, rotation=45, ha="right", fontsize=8.5)
    ax.set_ylabel("Coefficient on Treated × Month (log trips differential)", fontsize=10)
    ax.set_title(
        "HVFHV Log Zone-Day Trips: Monthly Event Study (M2, Two-Way FE, Zone-Clustered 95% CI)",
        fontsize=11.5,
        fontweight="bold",
        pad=10,
    )
    ax.grid(axis="y", linestyle=":", alpha=0.5)

    wald_text = (
        f"2024 Pre-Trend Joint Wald Test (H0: all 11 2024 coefs = 0)\n"
        f"chi2({summary['wald_df']}) = {summary['wald_stat']:.3f}, p = {summary['wald_pval']:.4g}"
    )
    ax.text(
        0.02,
        0.04,
        wald_text,
        transform=ax.transAxes,
        fontsize=9,
        bbox={"boxstyle": "round,pad=0.4", "facecolor": "#f9f9f9", "edgecolor": "#bbbbbb"},
        verticalalignment="bottom",
    )
    ax.legend(loc="upper left", fontsize=8.5, frameon=True)

    PLOT_PATH.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(PLOT_PATH)
    plt.close(fig)


def compute_2024_zone_weights(con: duckdb.DuckDBPyConnection) -> pd.Series:
    """Compute each zone's 2024 mean daily trips_main across all 366 days of 2024."""
    df_2024, _ = load_zone_day_panel(
        con,
        treat_group="treated",
        outcome_col="trips_main",
        start_date="2024-01-01",
        end_date="2024-12-31",
    )
    # Use full 366-day denominator from 2024 calendar
    totals = df_2024.groupby("zone_id")["trips"].sum()
    return totals / 366.0


def fmt_pct(val: float) -> str:
    """Format fractional change as signed percentage."""
    return f"{val * 100:+.2f}%"


def main() -> None:
    """Run all pre-registered Step 5a DiD specifications and write docs/did_results.md & plot."""
    if not DB_PATH.exists():
        print(f"ERROR: Missing {DB_PATH.as_posix()}", file=sys.stderr)
        sys.exit(1)

    con = duckdb.connect(str(DB_PATH), read_only=True)
    weights_2024 = compute_2024_zone_weights(con)

    single_specs = [
        run_single_did(
            con,
            "M1",
            "Baseline TWFE DiD (`log(trips_main)`, post >= 2025-01-05)",
            treat_group="treated",
            outcome_col="trips_main",
            start_date="2024-01-01",
            end_date="2025-12-31",
            cutoff_date=POLICY_DATE,
        ),
        run_single_did(
            con,
            "M3",
            "2024 Placebo TWFE DiD (`log(trips_main)`, fake post >= 2024-07-01)",
            treat_group="treated",
            outcome_col="trips_main",
            start_date="2024-01-01",
            end_date="2024-12-31",
            cutoff_date=PLACEBO_DATE,
        ),
        run_single_did(
            con,
            "R1",
            "Strict trips robustness (`log(trips_strict)`, post >= 2025-01-05)",
            treat_group="treated",
            outcome_col="trips_strict",
            start_date="2024-01-01",
            end_date="2025-12-31",
            cutoff_date=POLICY_DATE,
        ),
        run_single_did(
            con,
            "R2",
            "2024 daily-volume-weighted TWFE DiD (`log(trips_main)`)",
            treat_group="treated",
            outcome_col="trips_main",
            start_date="2024-01-01",
            end_date="2025-12-31",
            cutoff_date=POLICY_DATE,
            zone_weights=weights_2024,
        ),
        run_single_did(
            con,
            "R3",
            "Excluding Dec 2024 & Dec 2025 (`log(trips_main)`)",
            treat_group="treated",
            outcome_col="trips_main",
            start_date="2024-01-01",
            end_date="2025-12-31",
            cutoff_date=POLICY_DATE,
            extra_date_filter="strftime(pickup_date, '%Y-%m') NOT IN ('2024-12', '2025-12')",
        ),
        run_single_did(
            con,
            "S1",
            "Border zones (`pu_group = 'border'`) vs control (`log(trips_main)`)",
            treat_group="border",
            outcome_col="trips_main",
            start_date="2024-01-01",
            end_date="2025-12-31",
            cutoff_date=POLICY_DATE,
        ),
        run_single_did(
            con,
            "S2",
            "Spillover zones (`pu_group = 'spillover'`) vs control (`log(trips_main)`)",
            treat_group="spillover",
            outcome_col="trips_main",
            start_date="2024-01-01",
            end_date="2025-12-31",
            cutoff_date=POLICY_DATE,
        ),
    ]

    m2_summary, m2_monthly = run_event_study(con)
    plot_event_study(m2_summary, m2_monthly)

    m3_rec = next(r for r in single_specs if r["spec_id"] == "M3")
    wald_pass = m2_summary["wald_pval"] >= 0.05
    placebo_pass = m3_rec["pval"] >= 0.05

    lines = [
        "# HVFHV Trip-Count Difference-in-Differences Results (Step 5a)",
        "",
        "Source: `mart_zone_hour` (`service = 'fhvhv'`), aggregated to zone-day and estimated with `linearmodels.PanelOLS` (zone FE + date FE, standard errors clustered by zone). All estimates below describe conditional relative differences between comparison groups and do not establish causal claims.",
        "",
        "## 1. Zero-Trip Grid Diagnostics",
        "",
        "Balanced `(zone x date)` grids were constructed for each specification; zone-days with `0` trips were dropped prior to taking `log(trips)`.",
        "",
        "| Spec | Group Pair | Completed Grid Rows | Zero-Trip Zone-Days Dropped (Comparison / Control) | Log-Model Observations | Zones (Comparison / Control) |",
        "|---|---|---:|---|---:|---|",
    ]

    for rec in single_specs:
        st = rec["stats"]
        lines.append(
            f"| **{rec['spec_id']}** | `{rec['treat_group']}` vs `control` | {st['grid_rows']:,} | "
            f"{st['zero_trip_rows']:,} ({st['zero_treat_rows']:,} / {st['zero_ctrl_rows']:,}) | "
            f"{rec['nobs']:,} | {st['est_treat_zones']} / {st['est_ctrl_zones']} |"
        )
    m2_st = m2_summary["stats"]
    lines.append(
        f"| **M2** | `treated` vs `control` | {m2_st['grid_rows']:,} | "
        f"{m2_st['zero_trip_rows']:,} ({m2_st['zero_treat_rows']:,} / {m2_st['zero_ctrl_rows']:,}) | "
        f"{m2_summary['nobs']:,} | {m2_st['est_treat_zones']} / {m2_st['est_ctrl_zones']} |"
    )

    lines.extend(
        [
            "",
            "## 2. Two-Way Fixed-Effects DiD Estimates (`M1`, `M3`, `R1`–`R3`, `S1`–`S2`)",
            "",
            "| Spec | Description | Beta | Clustered SE | 95% CI (Beta) | Percent Effect `exp(beta)-1` | 95% CI (%) | p-value | Observations | Zones (Comp / Ctrl) |",
            "|---|---|---:|---:|---|---:|---|---:|---:|---|",
        ]
    )

    for rec in single_specs:
        st = rec["stats"]
        lines.append(
            f"| **{rec['spec_id']}** | {rec['label']} | {rec['beta']:+.6f} | {rec['se']:.6f} | "
            f"[{rec['ci_low']:+.6f}, {rec['ci_high']:+.6f}] | {fmt_pct(rec['pct'])} | "
            f"[{fmt_pct(rec['pct_low'])}, {fmt_pct(rec['pct_high'])}] | {rec['pval']:.4g} | "
            f"{rec['nobs']:,} | {st['est_treat_zones']} / {st['est_ctrl_zones']} |"
        )

    lines.extend(
        [
            "",
            "## 3. Diagnostic Checks (Pre-Trends & Placebo)",
            "",
            f"- **M2 2024 Joint Wald Pre-Trend Test** ($H_0$: all 11 `2024-01`..`2024-11` interactions = 0): "
            f"`chi2({m2_summary['wald_df']}) = {m2_summary['wald_stat']:.3f}`, `p = {m2_summary['wald_pval']:.4g}` -> "
            f"**{'PASS (fail to reject H0 at alpha=0.05)' if wald_pass else 'FAIL (reject H0 at alpha=0.05: non-zero pre-2025 differential trend)'}**.",
            f"- **M3 2024 Placebo Test** (`post >= 2024-07-01` on 2024 only): "
            f"`beta = {m3_rec['beta']:+.6f}`, `SE = {m3_rec['se']:.6f}`, `p = {m3_rec['pval']:.4g}` -> "
            f"**{'PASS (not statistically significant at alpha=0.05)' if placebo_pass else 'FAIL (statistically significant placebo differential at alpha=0.05)'}**.",
            "",
            "## 4. M2 Monthly Event-Study Estimates (Reference Month = `2024-12`, Excluding `2025-01-01`..`04`)",
            "",
            f"Observations: **{m2_summary['nobs']:,}**; Zones: **{m2_st['est_treat_zones']} treated / {m2_st['est_ctrl_zones']} control**; Plot: `docs/event_study.png`.",
            "",
            "| Month | Beta | Clustered SE | 95% CI (Beta) | Percent Effect `exp(beta)-1` | 95% CI (%) | p-value |",
            "|---|---:|---:|---|---:|---|---:|",
        ]
    )

    for r in m2_monthly:
        if r["is_ref"]:
            lines.append(f"| `{r['month']}` *(ref)* | +0.000000 | — | — | +0.00% | — | — |")
        else:
            lines.append(
                f"| `{r['month']}` | {r['beta']:+.6f} | {r['se']:.6f} | "
                f"[{r['ci_low']:+.6f}, {r['ci_high']:+.6f}] | {fmt_pct(r['pct'])} | "
                f"[{fmt_pct(r['pct_low'])}, {fmt_pct(r['pct_high'])}] | {r['pval']:.4g} |"
            )

    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {RESULTS_PATH.as_posix()} and {PLOT_PATH.as_posix()}")


if __name__ == "__main__":
    main()
