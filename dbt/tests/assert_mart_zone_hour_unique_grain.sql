select
    service,
    company,
    pickup_date,
    pickup_hour,
    pu_zone_id,
    pu_group,
    do_group,
    payment_type,
    count(*) as row_count
from {{ ref('mart_zone_hour') }}
group by 1, 2, 3, 4, 5, 6, 7, 8
having count(*) > 1
