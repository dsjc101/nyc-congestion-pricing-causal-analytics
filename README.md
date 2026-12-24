# NYC Congestion Pricing: Mobility Data Warehouse & Causal Analytics

A DuckDB + dbt warehouse, econometric analysis and Power BI dashboard built on 806,694,067 NYC TLC trip records (2023-2025). A simple difference-in-differences put Uber/Lyft pickups in the toll zone 9.38% lower relative to outer-borough zones, but it failed its pre-trend and placebo tests; a drift adjustment added after seeing that result gives -0.67% (no clearly detectable additional change). With the same adjustment, trip speed was 2.86% higher relative to control (fading over 2025, exploratory), driver pay per trip hour 4.89% higher (sensitive to baseline), and tip rate showed no detectable change.

'Causal' in the title refers to the method attempted. Its assumptions failed testing, so no causal effect is claimed.

---

## Key Findings (HVFHV Treated vs. Control Zones)

All econometric estimates describe conditional relative differences between comparison groups and do not claim that the toll caused any outcome. Headline outcome models use stacked `P2 = P1-real - P1-placebo` with `(zone × calendar-month × pair)` and `(date × pair)` fixed effects, zone-clustered standard errors, and `Jan 1–4` excluded in every year (`docs/preperiod_results.md`, `docs/outcome_results.md`).

| Measure | Specification | Headline Estimate (95% CI) | p-value | Obs | Interpretation |
|---|---|---:|---:|---:|---|
| **HVFHV trips** *(naive)* | `M1` TWFE (2024–2025) | **-9.38%** `[-10.44%, -8.31%]` | `1.295e-60` | `166,322` | Fails 2024 pre-trend (`p = 5.147e-57`) & placebo (`-4.28%`, `p = 1.148e-11`) |
| **HVFHV trips** *(headline)* | `P2` stacked (2023–2025) | **-0.67%** `[-2.27%, +0.95%]` | `0.4141` | `328,954` | No clearly detectable additional change (`P1-real -9.68%` vs `P1-placebo -9.07%`) |
| **O1: Log speed** *(Uber/Lyft pickups)* | `P2` stacked (unweighted) | **+2.86%** `[+2.47%, +3.24%]` | `9.915e-50` | `328,954` | Rose relative to control, fading over 2025 (exploratory); `money_trips`-weighted `+3.01%` |
| **O2: Log driver pay / trip hr** *(excl. wait)* | `P2` stacked (unweighted) | **+4.89%** `[+4.52%, +5.27%]` | `9.843e-153` | `328,951` | Sensitive to baseline (`P1-placebo -0.97%`, `P1-real +3.88%`); weighted `+4.75%` |
| **O3: Tip rate** *(`sum_tips / sum_base_fare`)* | `P2` stacked (levels, pp) | **+0.0056 pp** `[-0.0405, +0.0518]` | `0.8112` | `328,954` | No detectable change; `money_trips`-weighted `+0.0145 pp` (`p = 0.2739`) |

Additional spatial robustness in Step 5a (`M1` spec, subject to the same pre-trend caveat): border zones (`6` zones, `S1`) shifted `-7.87%` (`p = 7.778e-12`) and spillover zones (`22` zones, `S2`) shifted `-6.32%` (`p = 1.564e-06`) ([`docs/did_results.md`](docs/did_results.md)).

---

## Dashboard Screenshots

Rendered from [`dashboard/nyc_congestion.pbip`](dashboard/nyc_congestion.pbip) in Power BI Desktop:

![Findings](docs/dashboard/Findings.png)
![Trips by year](docs/dashboard/Trips%20by%20year.png)
![Speed, pay and tips](docs/dashboard/Speed,%20pay%20and%20tips.png)
![Method and limitations](docs/dashboard/Method%20and%20limitations.png)

---

## Architecture

```
raw (TLC Parquet + zone lookup/shapefile)
  └─▶ staging (dbt views in DuckDB: stg_zones, stg_yellow, stg_green, stg_fhvhv, stg_trips)
        └─▶ marts (dbt tables: int_fhvhv_zone_hour_2023..2025_h1/h2, int_yellow_twins, mart_zone_hour)
              ├─▶ analysis (linearmodels PanelOLS: did_trips.py, preperiod_check.py, did_outcomes.py)
              └─▶ Power BI (scripts/export_dashboard.py CSVs ──▶ PBIP/TMDL/PBIR report)
```

---

## Data Scale

All raw totals below reconcile [`docs/data_manifest.csv`](docs/data_manifest.csv) against [`docs/data_quality.md`](docs/data_quality.md):

| Service | Months | Files | Raw Rows | Rows Removed | Trips in Mart (`trips_main`) |
|---|---|---:|---:|---|---:|
| `fhvhv` (Uber/Lyft) | `2023-01`–`2025-12` | 36 | 715,550,152 | 0 | 715,550,152 |
| `yellow` | `2024-01`–`2025-12` | 24 | 89,892,322 | 634 out-of-month + 1,248,639 negative twin rows (the negative row only, not the pair) | 88,643,049 |
| `green` | `2024-01`–`2025-12` | 24 | 1,251,593 | 412 out-of-month | 1,251,181 |
| **Total** | `2023-01`–`2025-12` | **84** | **806,694,067** | **1,046 out-of-month + 1,248,639 negative twin rows** | **805,444,382** |

Download footprint is `19,109,475,344` bytes (`17.80 GiB` / `19.11 GB`) across the `84` trip Parquet files plus `2` zone reference files (`taxi_zone_lookup.csv`, `taxi_zones.zip`; `19,110,510,249` bytes total), spanning `265` classified TLC zones (`38` treated, `191` control, `22` spillover, `6` border, `5` excluded, `3` airport; [`docs/zone_classification.csv`](docs/zone_classification.csv)).

---

## Empirical Method

1. **Sample & Control Rules ([`docs/analysis_plan.md`](docs/analysis_plan.md)):** `treated` uses HVFHV pickups in the `38` Manhattan CBD zones (`all` drop-offs); `control` uses HVFHV pickups in the `191` outer-borough control zones **excluding drop-offs into `treated` or `excluded` zones** (`do_group NOT IN ('treated', 'excluded')`). Balanced `(zone × date)` grids are built first and zero-trip / zero-denominator zone-days are dropped and logged before taking logs.
2. **Step 5a — Simple DiD (`M1`) & Diagnostic Failures ([`docs/did_results.md`](docs/did_results.md)):** Standard two-way fixed-effects DiD (zone FE, date FE, zone-clustered SEs, `post >= 2025-01-05`) on `2024–2025` gave **`-9.38%`** (`-9.4%` rounded, `beta = -0.098537`, `p = 1.295e-60`). However, it failed both Step 5a diagnostics planned before the estimates were run: the `M2` 2024 monthly event-study joint Wald pre-trend test gave `chi2(11) = 296.349` (`p = 5.147e-57`) and the `M3` 2024 in-time placebo (`post >= 2024-07-01`) gave `-4.28%` (`p = 1.148e-11`).
3. **Step 5b — 2023 Pre-Period Check (`P1` & `P2`, [`docs/preperiod_results.md`](docs/preperiod_results.md)):** Added after seeing Step 5a results; incorporates 2023 HVFHV trips (excluding `Jan 1–4` in every year) with `zone × calendar-month` and `date` fixed effects, revealing a strong pre-existing `2023 -> 2024` relative decline in `P1-placebo` (`-9.07%`, `p = 7.022e-34`) alongside `2024 -> 2025` `P1-real` (`-9.68%`, `p = 6.946e-66`). Subtracting them in the stacked `P2` specification reduced the trip-volume estimate to **`-0.67%`** (`95% CI [-2.27%, +0.95%]`, `p = 0.4141`).
4. **Step 5c — Speed, Driver Pay & Tips ([`docs/outcome_results.md`](docs/outcome_results.md)):** Added after seeing Step 5a results (with its specification recorded before running Step 5c); applies the same `38 / 191` sample, `Jan 1–4` exclusion, and stacked `P2` estimator to zone-day speed (`O1`), driver pay per trip hour (`O2`), and tip rate (`O3`), with `money_trips`-weighted robustness specifications. `2,180` cells are dropped for `O1` and `O3`, and `2,183` cells for `O2` (`2,180` zero denominators plus `3` non-positive pay numerators).

---

## Limitations

- **Pre-Trend & Identification Assumptions:** Parallel trends fail in 2024 (`M2`, `M3`), and stacked `P2` assumes the `2023 -> 2024` relative trend would have persisted at the same rate in `2024 -> 2025`.
- **Within-Year Dynamics & Baseline Sensitivity:** `O1` speed gaps rose relative to control in early 2025 and faded over 2025 (exploratory), while `O2` driver pay is sensitive to baseline (`P1-placebo` `-0.97%` vs `P1-real` `+3.88%`).
- **Outcome Measurement Scope:** `O1` speed is measured **only on Uber/Lyft (`fhvhv`) trips picked up in these zones** and is a trip average, so a change in which trips are taken can move it; `O2` driver pay is per **trip hour** and **excludes waiting time** (`docs/outcome_results.md`).
- **Shared Network / Spillovers:** Control pickups exclude drop-offs into `treated` and `excluded` zones, yet vehicles and road segments still interact across corridor boundaries.
- **2023 Yellow & Green Gap:** Only HVFHV was ingested for `2023` (`docs/data_quality.md`); Yellow and Green are absent in `2023` (labeled as missing in the dashboard rather than zero) and excluded from DiD.
- **Yellow Flex Fare & Negative-Fare Anomalies ([`docs/negative_fares.md`](docs/negative_fares.md)):** Yellow contains `3,579,638` negative-fare rows (`3.98%`, `100.00%` `VendorID=2` Curb Mobility, `60.74%` Flex Fare `payment_type=0`), of which `1,248,639` (`34.88%`) cancel out via opposite-sign twin pairs (`int_yellow_twins`) and `2,330,999` remain unpaired; it also contains `596,723` `flag_bad_duration` rows (`93.18%` zero seconds). Yellow's 2025 outer-borough trip rise is descriptive only and driven heavily by Flex Fare records.

---

## Exact Steps to Reproduce

Built and tested on **Python 3.12.1** (Windows PowerShell). Total TLC download size is **`17.80 GiB` / `19.11 GB`** (`19,109,475,344` bytes across `84` trip Parquet files + `2` reference files; `19,110,510,249` bytes total). Zone groups in [`docs/zone_classification.csv`](docs/zone_classification.csv) are committed and locked, and running the reporting and analysis scripts below overwrites files in `docs/`.

```powershell
# 1. Python 3.12.1 environment (tested on Windows PowerShell)
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-lock.txt

# 2. Download TLC Parquet & reference files (~17.80 GiB / 19.11 GB total: 2024-2025 all services + 2023 HVFHV)
python scripts\download.py
python scripts\download.py --hvfhv-2023

# 3. Inspect raw schemas & build dbt warehouse in DuckDB (data/warehouse/nyc.duckdb; run from repo root)
python scripts\schema_report.py
dbt build --project-dir dbt --profiles-dir dbt

# 4. Run staging reconciliation, diagnostics, and mart checks (overwrites docs/*.md)
python scripts\data_quality.py
python scripts\diagnose_negative_fares.py
python scripts\mart_checks.py

# 5. Run econometric models & generate plots / result docs (overwrites docs/*results.md & docs/*.png)
python analysis\did_trips.py
python analysis\preperiod_check.py
python analysis\did_outcomes.py

# 6. Export dashboard CSVs & open Power BI report
python scripts\export_dashboard.py
```

When opening [`dashboard/nyc_congestion.pbip`](dashboard/nyc_congestion.pbip) in Power BI Desktop, update the Power Query parameter **`CsvFolderPath`** (currently `<PATH_TO_REPO>\dashboard\data` in [`expressions.tmdl`](dashboard/nyc_congestion.SemanticModel/definition/expressions.tmdl)) to the absolute path of your local `dashboard\data` directory, then click **Refresh**. Optional PBIR validation uses `@microsoft/powerbi-report-authoring-cli`: `powerbi-report-author validate "dashboard\nyc_congestion.Report"`.

---

