# Pre-Registered Analysis Plan — HVFHV Trip-Count Difference-in-Differences

**Project:** NYC Congestion Pricing: Mobility Data Warehouse & Causal Analytics  
**Stage:** Step 5a (HVFHV trip-count models only; fares, tips, driver pay, and Yellow are out of scope)

---

## 1. Data Source & Sample Construction

- **Source table:** `mart_zone_hour` and `stg_zones` in `data/warehouse/nyc.duckdb`.
- **Service filter:** `service = 'fhvhv'` only.
- **Window:** `2024-01-01` through `2025-12-31` (`731` calendar days: `366` in 2024, `365` in 2025).
- **Policy date:** `2025-01-05` (`2025-01-01` through `2025-01-04` are pre-period).
- **Aggregation:** Aggregate `mart_zone_hour` to `(zone_id, pickup_date)` using `SUM(trips_main)` (and `SUM(trips_strict)` for `R1`).
- **Comparison groups (from `stg_zones.zone_group`):**
  - **Treated:** `pu_group = 'treated'`, all destinations (`38` zones).
  - **Control:** `pu_group = 'control'` AND `do_group NOT IN ('treated', 'excluded')` (`191` zones).
  - **Border (S1):** `pu_group = 'border'`, all destinations (`6` zones), compared against the same `control` definition.
  - **Spillover (S2):** `pu_group = 'spillover'`, all destinations (`22` zones), compared against the same `control` definition.
- **Grid completion and zero-trip handling:**
  - For each specification, construct the complete balanced Cartesian grid of `(zones in comparison groups) x (calendar dates in specification window)` with missing cells filled as `0`.
  - Count and report the exact number of zero-trip zone-days in the completed grid, then drop zero-trip zone-days before taking `log(trips)` in all log-linear models.

---

## 2. Pre-Specified Model Specifications

All models are estimated with `linearmodels.panel.PanelOLS` using two-way fixed effects (zone fixed effects `entity_effects=True` and calendar-date fixed effects `time_effects=True`) and standard errors clustered by zone (`cov_type="clustered"`, `cluster_entity=True`). All interpretations describe observed relative associations and conditional differences, without making causal claims.

1. **M1 (Baseline two-way FE DiD):**
   $$\log(\text{trips\_main}_{z,t}) = \alpha_z + \gamma_t + \beta (\text{treated}_z \times \text{post}_t) + \varepsilon_{z,t}$$
   where $\text{post}_t = \mathbb{I}(\text{pickup\_date}_t \ge \text{2025-01-05})$.

2. **M2 (Monthly Event Study & Pre-Trend Test):**
   $$\log(\text{trips\_main}_{z,t}) = \alpha_z + \gamma_t + \sum_{m \in \text{2024-01..2025-12},\, m \ne \text{2024-12}} \beta_m (\text{treated}_z \times \mathbb{I}(\text{month}_t = m)) + \varepsilon_{z,t}$$
   - Excludes `2025-01-01` through `2025-01-04` so `2025-01` reflects post-policy days (`2025-01-05..2025-01-31`) only.
   - Reference month is `2024-12`.
   - **Pre-trend test:** Joint Wald test that all 11 pre-period 2024 interaction coefficients ($\beta_{\text{2024-01}}, \dots, \beta_{\text{2024-11}}$) are jointly zero ($\alpha = 0.05$).
   - **Plot:** `docs/event_study.png` showing monthly point estimates with 95% confidence intervals.

3. **M3 (In-Time Placebo on 2024 Only):**
   - M1 specification restricted to `2024-01-01` through `2024-12-31`, with fake policy indicator $\text{post\_placebo}_t = \mathbb{I}(\text{pickup\_date}_t \ge \text{2024-07-01})$.

4. **R1 (Strict Trip Count Robustness):**
   - M1 specification with `log(trips_strict)` as the dependent variable instead of `log(trips_main)`.

5. **R2 (2024-Volume-Weighted Robustness):**
   - M1 specification weighted by each zone's 2024 mean daily `trips_main` (average over all 366 days of 2024 in the completed grid).

6. **R3 (Excluding December 2024 and December 2025):**
   - M1 specification excluding `2024-12-01..2024-12-31` and `2025-12-01..2025-12-31`.

7. **S1 (Border Zone Comparison):**
   - M1 specification replacing `treated` zones with `border` zones (`pu_group = 'border'`, all destinations) compared against `control` zones.

8. **S2 (Spillover Zone Comparison):**
   - M1 specification replacing `treated` zones with `spillover` zones (`pu_group = 'spillover'`, all destinations) compared against `control` zones.

---

## 3. Reported Outputs (`docs/did_results.md`)

- Grid completion counts and zero-trip zone-day counts dropped per specification.
- For every model (and every event-study month in `M2`): point estimate ($\hat{\beta}$), clustered standard error, 95% confidence interval, percent change ($\exp(\hat{\beta}) - 1$), p-value, observations, and zones per group.
- Explicit pass/fail reporting for the `M2` 2024 joint Wald pre-trend test and the `M3` placebo test.


---

## 4. Step 5b Pre-Period Check Addendum (Added after seeing Step 5a results)

Because `M2` (2024 joint Wald pre-trend test) and `M3` (2024 placebo test) failed in Step 5a, HVFHV 2023 data are added solely to evaluate pre-existing treated-vs-control drift using the specifications below:

1. **P1 (Zone-by-Calendar-Month Seasonality DiD):**
   $$\log(\text{trips\_main}_{z,t}) = \alpha_{z, m(t)} + \gamma_t + \beta (\text{treated}_z \times \text{later\_year}_t) + \varepsilon_{z,t}$$
   - Fixed effects: `zone × calendar-month` ($\alpha_{z, m(t)}$) and calendar `date` ($\gamma_t$).
   - Standard errors clustered by `zone_id`.
   - Sample: same `treated` (`pu_group = 'treated'`, all destinations) and `control` (`pu_group = 'control' AND do_group NOT IN ('treated', 'excluded')`) groups and zero-trip grid handling as `M1`, excluding January 1–4 in every year (`01-01`..`01-04`).
   - Run twice:
     - **P1-placebo:** `2023` vs `2024` (`2023-01-05..2023-12-31` and `2024-01-05..2024-12-31`, `later_year = 2024`).
     - **P1-real:** `2024` vs `2025` (`2024-01-05..2024-12-31` and `2025-01-05..2025-12-31`, `later_year = 2025`).

2. **P2 (Drift-Adjusted Difference `P1-real - P1-placebo`):**
   - Estimated in a single stacked regression across both two-year pairs (`pair ∈ {placebo_23_24, real_24_25}`), with `(zone × calendar_month × pair)` fixed effects, `(date × pair)` fixed effects, and standard errors clustered at the `zone_id` level (`clusters=zone_id`), yielding $\hat{\beta}_{P2} = \hat{\beta}_{\text{real}} - \hat{\beta}_{\text{placebo}}$ and its zone-clustered standard error. (Assumes any earlier 2023→2024 drift would have continued at the same rate in 2024→2025.)

3. **Fixed Decision Rule:**
   - If $|\hat{\beta}_{\text{placebo}}| < 0.02$: report `P1-real` with a caveat.
   - If $0.02 \le |\hat{\beta}_{\text{placebo}}| < |\hat{\beta}_{\text{real}}|$: report both `P1-real` and `P2` (drift-adjusted).
   - If $|\hat{\beta}_{\text{placebo}}| \ge |\hat{\beta}_{\text{real}}|$: state that the effect cannot be identified.


---

## 5. Step 5c Outcome Specifications (Pre-Registered Before Estimation)

Zone-day outcomes from `mart_zone_hour` (`service = 'fhvhv'`) using the exact same treated and control zone-pair definitions, calendar window (excluding January 1–4 in every year), fixed effects, and zone-level clustering as Step 5b (`P1` and `P2`):

1. **Sample & Grid Handling:**
   - **Treated:** `pu_group = 'treated'`, all destinations (`38` zones).
   - **Control:** `pu_group = 'control'` AND `do_group NOT IN ('treated', 'excluded')` (`191` zones).
   - **Calendar pairs (excluding `01-01` through `01-04` in every year):**
     - `P1-placebo`: `2023-01-05..2023-12-31` vs `2024-01-05..2024-12-31` (`later_year = 2024`).
     - `P1-real`: `2024-01-05..2024-12-31` vs `2025-01-05..2025-12-31` (`later_year = 2025`).
     - `P2` (stacked): single stacked regression across `{placebo_23_24, real_24_25}`.
   - **Zero-denominator and non-positive log-argument handling:**
     - Construct the balanced `(zone_id x pickup_date)` grid over each pair window.
     - Drop cells with zero/missing denominators (`sum_trip_seconds <= 0` or missing for `O1` and `O2`; `sum_base_fare <= 0` or missing for `O3`) and cells where a log outcome argument is non-positive (`sum_trip_miles <= 0` for `O1`; `sum_driver_pay <= 0` for `O2`), reporting exact dropped cell counts.

2. **Zone-Day Outcomes (`mart_zone_hour` sums):**
   - **O1 (Log Speed):**
     $$\log(\text{speed}_{z,t}) = \log\left(\frac{\text{sum\_trip\_miles}_{z,t}}{\text{sum\_trip\_seconds}_{z,t} / 3600}\right)$$
     *(Speed is measured only on Uber/Lyft HVFHV trips picked up in these zones.)*
   - **O2 (Log Driver Pay per Trip Hour):**
     $$\log(\text{pay\_per\_trip\_hour}_{z,t}) = \log\left(\frac{\text{sum\_driver\_pay}_{z,t}}{\text{sum\_trip\_seconds}_{z,t} / 3600}\right)$$
     *(Driver pay is per trip hour and excludes waiting time.)*
   - **O3 (Tip Rate, in levels):**
     $$\text{tip\_rate}_{z,t} = \frac{\text{sum\_tips}_{z,t}}{\text{sum\_base\_fare}_{z,t}}$$
     Estimated in levels and reported in percentage points (`100 x beta`).

3. **Estimators, Robustness & Reporting:**
   - For each outcome (`O1`, `O2`, `O3`), estimate **P1-placebo** (`2023` vs `2024`), **P1-real** (`2024` vs `2025`), and **P2** (stacked `P1-real - P1-placebo`), with `zone x calendar-month` FE and `date` FE for `P1`, `(zone x calendar-month x pair)` FE and `(date x pair)` FE for `P2`, and standard errors clustered by `zone_id`.
   - **Robustness:** Re-estimate `P1-placebo`, `P1-real`, and `P2` for every outcome weighted by zone-day `money_trips` (`SUM(money_trips)`).
   - **Headline & Reporting:** `P2` is the headline estimate for every outcome. All results (including null estimates) are reported in `docs/outcome_results.md`, along with monthly treated-minus-control gap plots in `docs/outcome_gaps.png`. No outcomes or specifications may be altered after viewing estimates, and all interpretations describe conditional relative differences without causal claims.
