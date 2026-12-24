# NYC Congestion Pricing: Mobility Data Warehouse & Causal Analytics

> **An apparent 9.4% drop in toll-zone Uber/Lyft pickups, relative to the outer boroughs, turns out to be mostly a trend that predates the toll.**

## The question

On **5 January 2025**, New York began charging vehicles to enter Manhattan at and south of 60th Street. For each trip touching the zone, passengers pay an extra **$1.50 on Uber/Lyft** and **$0.75 on taxis**.

This project asks what changed inside the zone after the toll began:

1. Did the number of trips fall?
2. Did riders shift between Uber/Lyft and Yellow taxis?
3. Did traffic move faster?
4. Did driver pay or tipping change?

## The data

Public trip records from the [NYC Taxi & Limousine Commission](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page). Each row is one trip, with pickup and drop-off time and zone, distance and fare details.

| Service | Months | Raw rows | Trips used |
|---|---|---:|---:|
| Uber/Lyft (HVFHV) | Jan 2023 to Dec 2025 | 715,550,152 | 715,550,152 |
| Yellow taxi | Jan 2024 to Dec 2025 | 89,892,322 | 88,643,049 |
| Green taxi | Jan 2024 to Dec 2025 | 1,251,593 | 1,251,181 |
| **Total** | | **806,694,067** | **805,444,382** |

**Cleaning.** 1,046 rows dated outside their file's month were removed. About 4% of Yellow rows had negative fares. Where a negative row had a matching positive row (1,248,639 cases), the negative one was dropped. The other negative-fare rows count as trips but are left out of money measures. Details: [data quality](docs/data_quality.md), [negative fares](docs/negative_fares.md).

## What I built

```
TLC Parquet files + zone map
  -> staging     (dbt views: cleaned trips and zones)
  -> marts       (dbt tables: one row per zone and hour)
  -> analysis    (Python, linearmodels: statistical models)
  -> dashboard   (Power BI: 4 pages)
```

The warehouse runs on DuckDB, with 23 dbt tests and row-count reconciliation between layers.

## How the comparison works

A before-and-after count is misleading, because many things besides the toll change over a year. So the toll zone is compared with places the toll does not directly charge. This method is called **difference-in-differences**.

- **Toll zone:** pickups in 38 Manhattan zones.
- **Comparison group:** pickups in 191 outer-borough zones, excluding trips that end in the toll zone.
- **Measure:** how the toll zone changed *relative to* the comparison group.

This only works if both groups would have moved together without the toll. So I tested that.

**Step 1: simple comparison, 2024 against 2025.** Toll-zone pickups were **9.38% lower** relative to the comparison group.

**Step 2: test it.** Both tests, planned before the estimates were run, failed:
- Month by month in 2024, before any toll, the two groups were not moving together.
- A fake toll date of July 2024 still produced a -4.28% "effect".

**Step 3: check the year before.** This step was added after seeing the results above.

| Period | Toll zone relative to comparison group |
|---|---:|
| 2023 to 2024 (no toll) | -9.07% |
| 2024 to 2025 (toll year) | -9.68% |
| **Difference between the two** | **-0.67%** (95% CI -2.27% to +0.95%) |

The difference is computed in logs, so it is not exactly the subtraction of the two percentages. Steps 2 and 3 compare each zone with the same calendar month a year earlier, leaving out 1 to 4 January.

The same two-year method was then applied to speed, driver pay and tips.

## Results

| Question | Result | How much to trust it |
|---|---|---|
| Uber/Lyft pickups | **-0.67%**, not statistically different from zero | No clearly detectable change beyond the earlier trend |
| Average Uber/Lyft trip speed | **+2.86%** (CI 2.47 to 3.24) | Faded during 2025; a change in which trips are taken could also move it |
| Driver pay per trip hour | **+4.89%** (CI 4.52 to 5.27) | Sensitive to the baseline year; excludes waiting time |
| Tip rate | **+0.0056 percentage points** (CI -0.0405 to +0.0518) | No detectable change |
| Uber/Lyft vs Yellow | Yellow's share of the two rose from 14.5% (2024) to 16.5% (2025), citywide | Description only; much of Yellow's growth is a different fare type (Flex Fare) |

## What this means

- **The simple answer is not reliable.** "Congestion pricing cut rides by 9%" is what a basic comparison suggests, but a fall of similar size happened the year before with no toll.
- **This does not show the toll had no effect.** The adjustment assumes the earlier trend would have continued at the same rate, and only one earlier year is available to support that.
- **Speed and pay are leads, not proof.** Both rose relative to the comparison group, but the caveats above apply.
- **No causal effect is claimed.** "Causal" in the title refers to the method attempted.

## Dashboard

![Findings](docs/dashboard/Findings.png)
![Trips by year](docs/dashboard/Trips%20by%20year.png)
![Speed, pay and tips](docs/dashboard/Speed,%20pay%20and%20tips.png)
![Method and limitations](docs/dashboard/Method%20and%20limitations.png)

## Limitations

- The two groups were already diverging before the toll.
- The year-before adjustment was chosen after seeing the first result.
- The groups share roads and vehicles, so the toll may also affect the comparison zones.
- Yellow and Green data were not loaded for 2023, so they are not part of the model.

## Full results

[Simple comparison and tests](docs/did_results.md) · [Year-before check](docs/preperiod_results.md) · [Speed, pay and tips](docs/outcome_results.md) · [Analysis plan](docs/analysis_plan.md) · [Zone groups](docs/zone_classification.csv)

## How to reproduce

Tested with Python 3.12.1 on Windows PowerShell. The download is about 19.1 GB. A fresh full run from download to dashboard has not been tested end to end. The scripts overwrite files in `docs/`.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-lock.txt

python scripts\download.py
python scripts\download.py --hvfhv-2023

python scripts\schema_report.py
New-Item -ItemType Directory -Force data\warehouse
dbt build --project-dir dbt --profiles-dir dbt

python scripts\data_quality.py
python scripts\diagnose_negative_fares.py
python scripts\mart_checks.py

python analysis\did_trips.py
python analysis\preperiod_check.py
python analysis\did_outcomes.py

python scripts\export_dashboard.py
```

Then open `dashboard/nyc_congestion.pbip` in Power BI Desktop, set the parameter `CsvFolderPath` to your local `dashboard\data` folder, and click Refresh.
