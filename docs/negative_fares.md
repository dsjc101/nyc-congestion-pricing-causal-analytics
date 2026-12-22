# Yellow Taxi Negative Fare & Bad Duration Diagnosis (2024-01 to 2025-12)

Scope: staging-equivalent Yellow rows (`89,891,688` rows across 24 files, matching `stg_yellow`; `3,579,638` rows with `base_fare < 0`, or `3.98%`).

## a. Negative Fare Rows and % by Month

| Month | Total Rows | Negative Fare Rows | Negative % |
|---|---:|---:|---:|
| `2024-01` | 2,964,606 | 37,447 | 1.26% |
| `2024-02` | 3,007,511 | 40,654 | 1.35% |
| `2024-03` | 3,582,605 | 58,464 | 1.63% |
| `2024-04` | 3,514,280 | 57,568 | 1.64% |
| `2024-05` | 3,723,800 | 59,947 | 1.61% |
| `2024-06` | 3,539,142 | 61,664 | 1.74% |
| `2024-07` | 3,076,856 | 58,650 | 1.91% |
| `2024-08` | 2,979,132 | 58,252 | 1.96% |
| `2024-09` | 3,632,981 | 73,083 | 2.01% |
| `2024-10` | 3,833,731 | 75,377 | 1.97% |
| `2024-11` | 3,646,319 | 71,470 | 1.96% |
| `2024-12` | 3,668,337 | 78,444 | 2.14% |
| `2025-01` | 3,475,204 | 144,118 | 4.15% |
| `2025-02` | 3,577,512 | 182,655 | 5.11% |
| `2025-03` | 4,145,224 | 208,724 | 5.04% |
| `2025-04` | 3,970,546 | 186,720 | 4.70% |
| `2025-05` | 4,591,821 | 325,266 | 7.08% |
| `2025-06` | 4,322,940 | 275,564 | 6.37% |
| `2025-07` | 3,898,956 | 247,088 | 6.34% |
| `2025-08` | 3,574,074 | 261,190 | 7.31% |
| `2025-09` | 4,251,008 | 252,718 | 5.94% |
| `2025-10` | 4,428,686 | 321,307 | 7.26% |
| `2025-11` | 4,181,420 | 395,093 | 9.45% |
| `2025-12` | 4,304,997 | 48,175 | 1.12% |
| **Total** | **89,891,688** | **3,579,638** | **3.98%** |

## b. Breakdown by `VendorID` and `payment_type`

Code meanings from `data_dictionary_trip_records_yellow.pdf`.

### By `VendorID`

| `VendorID` | Meaning | Total Rows | Negative Fare Rows | Negative % (within Vendor) | Share of All Negative Rows |
|---:|---|---:|---:|---:|---:|
| `1` | Creative Mobile Technologies, LLC | 19,302,791 | 0 | 0.00% | 0.00% |
| `2` | Curb Mobility, LLC | 70,026,715 | 3,579,638 | 5.11% | 100.00% |
| `6` | Myle Technologies Inc | 26,051 | 0 | 0.00% | 0.00% |
| `7` | Helix | 536,131 | 0 | 0.00% | 0.00% |

### By `VendorID` and `payment_type`

| `VendorID` | Vendor Meaning | `payment_type` | Payment Meaning | Total Rows | Negative Fare Rows | Negative % (within Cell) | Share of All Negative Rows |
|---:|---|---:|---|---:|---:|---:|---:|
| `1` | Creative Mobile Technologies, LLC | `0` | Flex Fare trip | 2,444,166 | 0 | 0.00% | 0.00% |
| `1` | Creative Mobile Technologies, LLC | `1` | Credit card | 14,278,619 | 0 | 0.00% | 0.00% |
| `1` | Creative Mobile Technologies, LLC | `2` | Cash | 2,234,609 | 0 | 0.00% | 0.00% |
| `1` | Creative Mobile Technologies, LLC | `3` | No charge | 215,646 | 0 | 0.00% | 0.00% |
| `1` | Creative Mobile Technologies, LLC | `4` | Dispute | 129,744 | 0 | 0.00% | 0.00% |
| `1` | Creative Mobile Technologies, LLC | `5` | Unknown | 7 | 0 | 0.00% | 0.00% |
| `2` | Curb Mobility, LLC | `0` | Flex Fare trip | 13,232,909 | 2,174,181 | 16.43% | 60.74% |
| `2` | Curb Mobility, LLC | `1` | Credit card | 46,766,213 | 1,369 | 0.00% | 0.04% |
| `2` | Curb Mobility, LLC | `2` | Cash | 7,891,452 | 330,637 | 4.19% | 9.24% |
| `2` | Curb Mobility, LLC | `3` | No charge | 379,679 | 190,773 | 50.25% | 5.33% |
| `2` | Curb Mobility, LLC | `4` | Dispute | 1,756,462 | 882,678 | 50.25% | 24.66% |
| `6` | Myle Technologies Inc | `0` | Flex Fare trip | 26,051 | 0 | 0.00% | 0.00% |
| `7` | Helix | `1` | Credit card | 460,807 | 0 | 0.00% | 0.00% |
| `7` | Helix | `2` | Cash | 68,266 | 0 | 0.00% | 0.00% |
| `7` | Helix | `3` | No charge | 4,561 | 0 | 0.00% | 0.00% |
| `7` | Helix | `4` | Dispute | 2,497 | 0 | 0.00% | 0.00% |

## c. Opposite-Sign Twin Analysis

Twin definition: same `VendorID`, `tpep_pickup_datetime`, `tpep_dropoff_datetime`, `PULocationID`, `DOLocationID`, and `fare_amount = -neg.fare_amount`.

| Metric | Count | % of Negative Rows |
|---|---:|---:|
| Total negative fare rows | 3,579,638 | 100.00% |
| Negative rows with at least one positive twin | 1,248,639 | 34.88% |
| Negative rows with no positive twin | 2,330,999 | 65.12% |
| One-to-one twin negative rows (`neg_cnt = 1` and `pos_cnt = 1`, across `1,248,634` keys) | 1,248,634 | 34.88% |
| Multi-row twin negative rows (`neg_cnt > 1` or `pos_cnt > 1`, across `4` keys) | 5 | 0.00% |
| — Breakdown: `neg_cnt > 1` & `pos_cnt = 1` | 0 | 0.00% |
| — Breakdown: `pos_cnt > 1` | 5 | 0.00% |

## d. Negative Fare % by Pickup `zone_group` (2024 vs 2025)

| Pickup `zone_group` | 2024 Rows | 2024 Negative Rows | 2024 Negative % | 2025 Rows | 2025 Negative Rows | 2025 Negative % |
|---|---:|---:|---:|---:|---:|---:|
| `airport` | 3,291,388 | 100,709 | 3.06% | 3,359,825 | 168,715 | 5.02% |
| `border` | 6,072,038 | 86,053 | 1.42% | 6,641,786 | 277,899 | 4.18% |
| `control` | 1,330,005 | 34,009 | 2.56% | 3,439,497 | 375,719 | 10.92% |
| `excluded` | 146,203 | 2,536 | 1.73% | 103,050 | 2,829 | 2.75% |
| `spillover` | 6,303,832 | 92,449 | 1.47% | 7,507,091 | 483,167 | 6.44% |
| `treated` | 24,025,834 | 415,264 | 1.73% | 27,671,139 | 1,540,289 | 5.57% |

## e. Yellow `flag_bad_duration` Breakdown

| Category | Rows | % of `flag_bad_duration` |
|---|---:|---:|
| Duration exactly `0` seconds | 556,004 | 93.18% |
| Duration negative (`< 0` seconds) | 3,810 | 0.64% |
| Duration over 6 hours (`> 21,600` seconds) | 36,909 | 6.19% |
| Null dropoff timestamp | 0 | 0.00% |
| **Total `flag_bad_duration`** | **596,723** | **100.00%** |
