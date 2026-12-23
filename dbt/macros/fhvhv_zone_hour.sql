{% macro fhvhv_zone_hour(month_start, month_end, include_fee=false) -%}
with zones as (
    select LocationID, zone_group from {{ ref('stg_zones') }}
)
select
    t.service,
    t.company,
    cast(t.pickup_at as date) as pickup_date,
    cast(extract(hour from t.pickup_at) as integer) as pickup_hour,
    t.pu_zone_id,
    zp.zone_group as pu_group,
    zd.zone_group as do_group,
    t.payment_type,
    count(*) as trips_main,
    count(*) filter (where t.base_fare >= 0 and not t.flag_bad_duration) as trips_strict,
    count(*) filter (where t.base_fare >= 0 and not t.flag_bad_duration and not t.flag_bad_distance) as money_trips,
    sum(t.base_fare) filter (where t.base_fare >= 0 and not t.flag_bad_duration and not t.flag_bad_distance) as sum_base_fare,
    sum(t.tips) filter (where t.base_fare >= 0 and not t.flag_bad_duration and not t.flag_bad_distance) as sum_tips,
    sum(t.driver_pay) filter (where t.base_fare >= 0 and not t.flag_bad_duration and not t.flag_bad_distance) as sum_driver_pay,
    cast(sum(t.trip_seconds) filter (where t.base_fare >= 0 and not t.flag_bad_duration and not t.flag_bad_distance) as bigint) as sum_trip_seconds,
    sum(t.trip_miles) filter (where t.base_fare >= 0 and not t.flag_bad_duration and not t.flag_bad_distance) as sum_trip_miles,
    cast(0 as bigint) as card_trips,
    cast(null as double) as card_fare,
    cast(null as double) as card_tips,
    {% if include_fee %}
    count(*) filter (where t.cbd_fee > 0) as fee_trips
    {% else %}
    cast(null as bigint) as fee_trips
    {% endif %}
from {{ ref('stg_fhvhv') }} t
inner join zones zp on t.pu_zone_id = zp.LocationID
inner join zones zd on t.do_zone_id = zd.LocationID
where t.file_month between '{{ month_start }}' and '{{ month_end }}'
group by 1, 2, 3, 4, 5, 6, 7, 8
{%- endmacro %}
