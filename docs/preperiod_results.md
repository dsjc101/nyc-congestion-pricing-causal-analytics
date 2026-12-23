# HVFHV 2023–2025 Pre-Period Drift Check Results (Step 5b)

Source: `mart_zone_hour` (`service = 'fhvhv'`), aggregated to zone-day (`trips_main`), excluding January 1–4 in every year. Estimated with `linearmodels.PanelOLS` using `zone x calendar-month` FE and `date` FE, standard errors clustered by `zone_id`. All estimates reflect conditional relative differences without causal claims.

## 1. Grid & Zero-Trip Diagnostics

| Model | Window (Excl. Jan 1–4) | Completed Grid Rows | Zero-Trip Zone-Days Dropped (Treated / Control) | Log-Model Observations | Zones (Treated / Control) |
|---|---|---:|---|---:|---|
| **P1-placebo** | `2023` vs `2024` | 165,567 | 1,118 (0 / 1,118) | 164,449 | 38 / 191 |
| **P1-real** | `2024` vs `2025` | 165,567 | 1,062 (0 / 1,062) | 164,505 | 38 / 191 |
| **P2 (stacked)** | `2023-2024` & `2024-2025` | 331,134 | 2,180 | 328,954 | 38 / 191 |

## 2. P1 and P2 Regression Estimates

| Model | Comparison | Beta | Clustered SE | 95% CI (Beta) | Percent Effect `exp(beta)-1` | 95% CI (%) | p-value | Observations |
|---|---|---:|---:|---|---:|---|---:|---:|
| **P1-placebo** | `2023` vs `2024` (`later_year = 2024`) | -0.095080 | 0.007834 | [-0.110436, -0.079725] | -9.07% | [-10.46%, -7.66%] | 7.022e-34 | 164,449 |
| **P1-real** | `2024` vs `2025` (`later_year = 2025`) | -0.101839 | 0.005937 | [-0.113476, -0.090202] | -9.68% | [-10.73%, -8.63%] | 6.946e-66 | 164,505 |
| **P2 (stacked)** | `P1-real` minus `P1-placebo` | -0.006759 | 0.008276 | [-0.022980, +0.009462] | -0.67% | [-2.27%, +0.95%] | 0.4141 | 328,954 |

## 3. Fixed Pre-Registered Decision Rule Outcome

- `|beta_placebo| = 0.095080`, `|beta_real| = 0.101839`
- **Matched condition:** `0.02 <= |placebo| < |real|`
- **Conclusion:** Report both P1-real and P2 (drift-adjusted): non-trivial 2023->2024 drift exists, smaller in magnitude than P1-real.

## 4. Monthly Treated Minus Control Mean `log(trips)` Gap by Year

Plot saved to `docs/gap_by_year.png` (excluding January 1–4 in every year; zero-trip zone-days omitted).

| Month | 2023 Gap | 2024 Gap | 2025 Gap | 2024 - 2023 | 2025 - 2024 |
|---|---:|---:|---:|---:|---:|
| `Jan` | +1.389533 | +1.308859 | +1.195866 | -0.080673 | -0.112994 |
| `Feb` | +1.416296 | +1.301247 | +1.205837 | -0.115049 | -0.095410 |
| `Mar` | +1.361857 | +1.246187 | +1.162189 | -0.115669 | -0.083999 |
| `Apr` | +1.393886 | +1.280202 | +1.206027 | -0.113684 | -0.074175 |
| `May` | +1.310328 | +1.258996 | +1.150718 | -0.051332 | -0.108278 |
| `Jun` | +1.332039 | +1.238455 | +1.108413 | -0.093584 | -0.130042 |
| `Jul` | +1.329672 | +1.230906 | +1.100846 | -0.098766 | -0.130060 |
| `Aug` | +1.265888 | +1.194656 | +1.067418 | -0.071232 | -0.127238 |
| `Sep` | +1.371783 | +1.255881 | +1.220591 | -0.115902 | -0.035290 |
| `Oct` | +1.371050 | +1.276955 | +1.222095 | -0.094094 | -0.054860 |
| `Nov` | +1.306223 | +1.224933 | +1.147071 | -0.081290 | -0.077861 |
| `Dec` | +1.274867 | +1.153501 | +1.033748 | -0.121366 | -0.119753 |
