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
