with mart_monthly as (
    select
        service,
        strftime(pickup_date, '%Y-%m') as file_month,
        sum(trips_main) as mart_trips_main
    from {{ ref('mart_zone_hour') }}
    group by 1, 2
),

staged_monthly as (
    select
        service,
        file_month,
        count(*) as staged_rows
    from {{ ref('stg_trips') }}
    group by 1, 2
),

twin_monthly as (
    select
        'yellow' as service,
        neg_file_month as file_month,
        count(*) as removed_negative_twins
    from {{ ref('int_yellow_twins') }}
    group by 1, 2
)

select
    coalesce(s.service, m.service) as service,
    coalesce(s.file_month, m.file_month) as file_month,
    coalesce(s.staged_rows, 0) as staged_rows,
    coalesce(m.mart_trips_main, 0) as mart_trips_main,
    coalesce(t.removed_negative_twins, 0) as removed_negative_twins
from staged_monthly s
full outer join mart_monthly m
  on s.service = m.service
 and s.file_month = m.file_month
left join twin_monthly t
  on s.service = t.service
 and s.file_month = t.file_month
where coalesce(m.mart_trips_main, 0) + coalesce(t.removed_negative_twins, 0) != coalesce(s.staged_rows, 0)
