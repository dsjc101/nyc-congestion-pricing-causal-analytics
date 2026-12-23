# HVFHV Zone-Day Outcome Results: Speed, Driver Pay, and Tip Rate (Step 5c)

Source: `mart_zone_hour` (`service = 'fhvhv'`), aggregated to zone-day on the Step 5b treated (`38` zones) and control (`191` zones) samples, excluding January 1–4 in every year. Estimated with `linearmodels.PanelOLS` using `zone x calendar-month` FE and `date` FE for `P1`, `(zone x calendar-month x pair)` FE and `(date x pair)` FE for `P2`, and standard errors clustered by `zone_id`. **P2 (drift-adjusted stacked difference `P1-real - P1-placebo`) is the headline estimate for every outcome.** All estimates describe conditional relative differences and do not establish causal claims.

Important measurement notes:
- **Speed (O1):** Measured only on Uber/Lyft (`fhvhv`) trips picked up in these zones (`sum_trip_miles / (sum_trip_seconds / 3600)`).
- **Driver pay (O2):** Driver pay is per **trip hour** (on-trip duration `sum_trip_seconds / 3600`) and **excludes waiting time**.
- **Tip rate (O3):** `sum_tips / sum_base_fare`, estimated in levels and reported in **percentage points (pp)**.

## 1. Headline P2 Summary (Unweighted & `money_trips`-Weighted)

| Outcome | Weighting | Headline P2 Estimate | Clustered SE | 95% CI | Transformed / Unit | p-value | Observations |
|---|---|---:|---:|---|---|---:|---:|
| **O1 (Log Speed)** | Unweighted (headline) | +0.028156 | 0.001899 | [+0.024435, +0.031878] | +2.86% [+2.47%, +3.24%] | 9.915e-50 | 328,954 |
| **O1 (Log Speed)** | `money_trips`-weighted | +0.029664 | 0.001719 | [+0.026294, +0.033034] | +3.01% [+2.66%, +3.36%] | 1.155e-66 | 328,954 |
| **O2 (Log Driver Pay per Trip Hour)** | Unweighted (headline) | +0.047762 | 0.001813 | [+0.044208, +0.051316] | +4.89% [+4.52%, +5.27%] | 9.843e-153 | 328,951 |
| **O2 (Log Driver Pay per Trip Hour)** | `money_trips`-weighted | +0.046387 | 0.002140 | [+0.042193, +0.050581] | +4.75% [+4.31%, +5.19%] | 4.052e-104 | 328,951 |
| **O3 (Tip Rate (levels, percentage points))** | Unweighted (headline) | +0.0056 pp | 0.0236 pp | [-0.0405, +0.0518] pp | levels (pp) | 0.8112 | 328,954 |
| **O3 (Tip Rate (levels, percentage points))** | `money_trips`-weighted | +0.0145 pp | 0.0133 pp | [-0.0115, +0.0405] pp | levels (pp) | 0.2739 | 328,954 |

## 2. Cells Dropped for Zero Denominators and Non-Positive Log Numerators

Balanced `(zone x date)` grids contain `165,567` cells per two-year pair (`229` zones x `723` days excluding Jan 1–4) and `331,134` cells in stacked `P2`.

| Outcome | Pair | Completed Grid Rows | Zero-Denominator Cells Dropped (Treated / Control) | Non-Positive Log-Numerator Cells Dropped (Treated / Control) | Total Dropped | Kept Observations | Zones (Treated / Control) |
|---|---|---:|---|---|---:|---:|---|
| **O1** | P1-placebo (2023 vs 2024) | 165,567 | 1,118 (0 / 1,118) | 0 (0 / 0) | 1,118 | 164,449 | 38 / 191 |
| **O1** | P1-real (2024 vs 2025) | 165,567 | 1,062 (0 / 1,062) | 0 (0 / 0) | 1,062 | 164,505 | 38 / 191 |
| **O1** | P2 (stacked) | 331,134 | 2,180 (0 / 2,180) | 0 (0 / 0) | 2,180 | 328,954 | 38 / 191 |
| **O2** | P1-placebo (2023 vs 2024) | 165,567 | 1,118 (0 / 1,118) | 1 (0 / 1) | 1,119 | 164,448 | 38 / 191 |
| **O2** | P1-real (2024 vs 2025) | 165,567 | 1,062 (0 / 1,062) | 2 (0 / 2) | 1,064 | 164,503 | 38 / 191 |
| **O2** | P2 (stacked) | 331,134 | 2,180 (0 / 2,180) | 3 (0 / 3) | 2,183 | 328,951 | 38 / 191 |
| **O3** | P1-placebo (2023 vs 2024) | 165,567 | 1,118 (0 / 1,118) | 0 (0 / 0) | 1,118 | 164,449 | 38 / 191 |
| **O3** | P1-real (2024 vs 2025) | 165,567 | 1,062 (0 / 1,062) | 0 (0 / 0) | 1,062 | 164,505 | 38 / 191 |
| **O3** | P2 (stacked) | 331,134 | 2,180 (0 / 2,180) | 0 (0 / 0) | 2,180 | 328,954 | 38 / 191 |

## 3. Full Estimates by Outcome (P1-placebo, P1-real, Headline P2)

### O1: Log Speed
*Measured only on Uber/Lyft HVFHV trips picked up in these zones.*

**Unweighted (Baseline)**

| Model | Comparison | Beta | Clustered SE | 95% CI (Beta) | Percent `exp(beta)-1` | 95% CI (%) | p-value | Observations |
|---|---|---:|---:|---|---:|---|---:|---:|
| **P1-placebo** | `2023` vs `2024` (`later_year = 2024`) | +0.010256 | 0.001395 | [+0.007521, +0.012991] | +1.03% | [+0.75%, +1.31%] | 1.999e-13 | 164,449 |
| **P1-real** | `2024` vs `2025` (`later_year = 2025`) | +0.038412 | 0.001481 | [+0.035510, +0.041314] | +3.92% | [+3.61%, +4.22%] | 4.525e-148 | 164,505 |
| **P2 (headline)** | `P1-real` minus `P1-placebo` | +0.028156 | 0.001899 | [+0.024435, +0.031878] | +2.86% | [+2.47%, +3.24%] | 9.915e-50 | 328,954 |

**Robustness: Weighted by `money_trips`**

| Model | Comparison | Beta | Clustered SE | 95% CI (Beta) | Percent `exp(beta)-1` | 95% CI (%) | p-value | Observations |
|---|---|---:|---:|---|---:|---|---:|---:|
| **P1-placebo** | `2023` vs `2024` (`later_year = 2024`) | +0.011415 | 0.001423 | [+0.008626, +0.014204] | +1.15% | [+0.87%, +1.43%] | 1.054e-15 | 164,449 |
| **P1-real** | `2024` vs `2025` (`later_year = 2025`) | +0.041079 | 0.001609 | [+0.037926, +0.044233] | +4.19% | [+3.87%, +4.52%] | 1.586e-143 | 164,505 |
| **P2 (headline)** | `P1-real` minus `P1-placebo` | +0.029664 | 0.001719 | [+0.026294, +0.033034] | +3.01% | [+2.66%, +3.36%] | 1.155e-66 | 328,954 |

### O2: Log Driver Pay per Trip Hour
*Driver pay is per trip hour (on-trip time) and excludes waiting time.*

**Unweighted (Baseline)**

| Model | Comparison | Beta | Clustered SE | 95% CI (Beta) | Percent `exp(beta)-1` | 95% CI (%) | p-value | Observations |
|---|---|---:|---:|---|---:|---|---:|---:|
| **P1-placebo** | `2023` vs `2024` (`later_year = 2024`) | -0.009716 | 0.001271 | [-0.012207, -0.007225] | -0.97% | [-1.21%, -0.72%] | 2.099e-14 | 164,448 |
| **P1-real** | `2024` vs `2025` (`later_year = 2025`) | +0.038046 | 0.001061 | [+0.035966, +0.040126] | +3.88% | [+3.66%, +4.09%] | 1.808e-280 | 164,503 |
| **P2 (headline)** | `P1-real` minus `P1-placebo` | +0.047762 | 0.001813 | [+0.044208, +0.051316] | +4.89% | [+4.52%, +5.27%] | 9.843e-153 | 328,951 |

**Robustness: Weighted by `money_trips`**

| Model | Comparison | Beta | Clustered SE | 95% CI (Beta) | Percent `exp(beta)-1` | 95% CI (%) | p-value | Observations |
|---|---|---:|---:|---|---:|---|---:|---:|
| **P1-placebo** | `2023` vs `2024` (`later_year = 2024`) | -0.009088 | 0.001547 | [-0.012119, -0.006056] | -0.90% | [-1.20%, -0.60%] | 4.208e-09 | 164,448 |
| **P1-real** | `2024` vs `2025` (`later_year = 2025`) | +0.037299 | 0.001268 | [+0.034814, +0.039785] | +3.80% | [+3.54%, +4.06%] | 1.338e-189 | 164,503 |
| **P2 (headline)** | `P1-real` minus `P1-placebo` | +0.046387 | 0.002140 | [+0.042193, +0.050581] | +4.75% | [+4.31%, +5.19%] | 4.052e-104 | 328,951 |

### O3: Tip Rate (levels, percentage points)
*sum_tips / sum_base_fare estimated in levels and reported in percentage points (100 x beta).*

**Unweighted (Baseline)**

| Model | Comparison | Estimate (pp) | Clustered SE (pp) | 95% CI (pp) | p-value | Observations |
|---|---|---:|---:|---|---:|---:|
| **P1-placebo** | `2023` vs `2024` (`later_year = 2024`) | -0.0319 pp | 0.0188 pp | [-0.0687, +0.0050] pp | 0.09039 | 164,449 |
| **P1-real** | `2024` vs `2025` (`later_year = 2025`) | -0.0262 pp | 0.0160 pp | [-0.0576, +0.0051] pp | 0.1007 | 164,505 |
| **P2 (headline)** | `P1-real` minus `P1-placebo` | +0.0056 pp | 0.0236 pp | [-0.0405, +0.0518] pp | 0.8112 | 328,954 |

**Robustness: Weighted by `money_trips`**

| Model | Comparison | Estimate (pp) | Clustered SE (pp) | 95% CI (pp) | p-value | Observations |
|---|---|---:|---:|---|---:|---:|
| **P1-placebo** | `2023` vs `2024` (`later_year = 2024`) | -0.0398 pp | 0.0123 pp | [-0.0639, -0.0157] pp | 0.001228 | 164,449 |
| **P1-real** | `2024` vs `2025` (`later_year = 2025`) | -0.0253 pp | 0.0119 pp | [-0.0486, -0.0020] pp | 0.03331 | 164,505 |
| **P2 (headline)** | `P1-real` minus `P1-placebo` | +0.0145 pp | 0.0133 pp | [-0.0115, +0.0405] pp | 0.2739 | 328,954 |

## 4. Monthly Treated Minus Control Outcome Gaps by Year

Plot saved to `docs/outcome_gaps.png` (excluding January 1–4 in every year; zero-denominator / non-positive log cells omitted).

| Month | O1 Gap 2023 | O1 Gap 2024 | O1 Gap 2025 | O2 Gap 2023 | O2 Gap 2024 | O2 Gap 2025 | O3 Gap 2023 (pp) | O3 Gap 2024 (pp) | O3 Gap 2025 (pp) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `Jan` | -0.074488 | -0.080615 | -0.011679 | +0.056188 | +0.018055 | +0.059890 | +2.1465 | +2.1288 | +2.1684 |
| `Feb` | -0.090883 | -0.088964 | -0.028669 | +0.043074 | +0.003365 | +0.060854 | +1.7809 | +2.0576 | +1.9392 |
| `Mar` | -0.066543 | -0.064951 | -0.004823 | +0.059031 | +0.019249 | +0.075332 | +2.2915 | +2.3369 | +2.1278 |
| `Apr` | -0.099799 | -0.088366 | -0.039255 | +0.045288 | +0.015329 | +0.046699 | +2.1624 | +2.2691 | +2.0748 |
| `May` | -0.068627 | -0.062292 | -0.039826 | +0.060287 | +0.036494 | +0.074229 | +2.2192 | +2.2128 | +2.0681 |
| `Jun` | -0.075273 | -0.066672 | -0.028664 | +0.046568 | +0.031792 | +0.076744 | +2.2744 | +2.2504 | +2.1385 |
| `Jul` | -0.103606 | -0.093686 | -0.057033 | +0.014604 | +0.005003 | +0.053822 | +2.2486 | +2.1695 | +2.1009 |
| `Aug` | -0.081495 | -0.081473 | -0.037282 | +0.013474 | +0.006906 | +0.057611 | +2.1699 | +2.0079 | +2.0573 |
| `Sep` | -0.117019 | -0.083120 | -0.058769 | +0.050038 | +0.043170 | +0.076116 | +2.0729 | +2.0491 | +2.1233 |
| `Oct` | -0.104312 | -0.085986 | -0.065762 | +0.031652 | +0.038530 | +0.065392 | +2.3197 | +2.1952 | +2.4039 |
| `Nov` | -0.093143 | -0.071876 | -0.061797 | +0.024254 | +0.055985 | +0.073970 | +2.4011 | +2.1061 | +2.2150 |
| `Dec` | -0.096363 | -0.081041 | -0.052003 | +0.043146 | +0.092274 | +0.102117 | +2.4335 | +2.3582 | +2.3869 |
