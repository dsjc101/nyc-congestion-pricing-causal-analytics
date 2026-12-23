with zones as (
    select
        LocationID,
        zone_group
    from {{ ref('stg_zones') }}
),

yellow_raw_agg as (
    select
        t.service,
        t.company,
        cast(t.pickup_at as date) as pickup_date,
        cast(extract(hour from t.pickup_at) as integer) as pickup_hour,
        t.pu_zone_id,
        zp.zone_group as pu_group,
        zd.zone_group as do_group,
        t.payment_type,
        count(*) as raw_rows,
        count(*) filter (where t.base_fare >= 0 and not t.flag_bad_duration) as raw_strict_trips,
        count(*) filter (where t.base_fare >= 0 and not t.flag_bad_duration and not t.flag_bad_distance) as raw_money_trips,
        coalesce(sum(t.base_fare) filter (where t.base_fare >= 0 and not t.flag_bad_duration and not t.flag_bad_distance), 0.0) as raw_sum_base_fare,
        coalesce(sum(t.tips) filter (where t.base_fare >= 0 and not t.flag_bad_duration and not t.flag_bad_distance), 0.0) as raw_sum_tips,
        coalesce(sum(t.trip_miles) filter (where t.base_fare >= 0 and not t.flag_bad_duration and not t.flag_bad_distance), 0.0) as raw_sum_trip_miles,
        count(*) filter (where t.payment_type = 1 and t.base_fare >= 0 and not t.flag_bad_duration and not t.flag_bad_distance) as raw_card_trips,
        coalesce(sum(t.base_fare) filter (where t.payment_type = 1 and t.base_fare >= 0 and not t.flag_bad_duration and not t.flag_bad_distance), 0.0) as raw_card_fare,
        coalesce(sum(t.tips) filter (where t.payment_type = 1 and t.base_fare >= 0 and not t.flag_bad_duration and not t.flag_bad_distance), 0.0) as raw_card_tips,
        count(*) filter (where t.cbd_fee > 0) as raw_fee_trips
    from {{ ref('stg_yellow') }} t
    inner join zones zp on t.pu_zone_id = zp.LocationID
    inner join zones zd on t.do_zone_id = zd.LocationID
    group by 1, 2, 3, 4, 5, 6, 7, 8
),

yellow_neg_twin_agg as (
    select
        cast(tw.pickup_at as date) as pickup_date,
        cast(extract(hour from tw.pickup_at) as integer) as pickup_hour,
        tw.pu_zone_id,
        zp.zone_group as pu_group,
        zd.zone_group as do_group,
        tw.neg_payment_type as payment_type,
        count(*) as neg_twin_rows,
        count(*) filter (where tw.neg_cbd_fee > 0) as neg_twin_fee_trips
    from {{ ref('int_yellow_twins') }} tw
    inner join zones zp on tw.pu_zone_id = zp.LocationID
    inner join zones zd on tw.do_zone_id = zd.LocationID
    group by 1, 2, 3, 4, 5, 6
),

yellow_pos_twin_agg as (
    select
        cast(tw.pickup_at as date) as pickup_date,
        cast(extract(hour from tw.pickup_at) as integer) as pickup_hour,
        tw.pu_zone_id,
        zp.zone_group as pu_group,
        zd.zone_group as do_group,
        tw.pos_payment_type as payment_type,
        count(*) filter (where not tw.pos_flag_bad_duration) as pos_twin_strict_trips,
        count(*) filter (where not tw.pos_flag_bad_duration and not tw.pos_flag_bad_distance) as pos_twin_money_trips,
        coalesce(sum(tw.pos_base_fare) filter (where not tw.pos_flag_bad_duration and not tw.pos_flag_bad_distance), 0.0) as pos_twin_base_fare,
        coalesce(sum(tw.pos_tips) filter (where not tw.pos_flag_bad_duration and not tw.pos_flag_bad_distance), 0.0) as pos_twin_tips,
        coalesce(sum(tw.pos_trip_miles) filter (where not tw.pos_flag_bad_duration and not tw.pos_flag_bad_distance), 0.0) as pos_twin_trip_miles,
        count(*) filter (where tw.pos_payment_type = 1 and not tw.pos_flag_bad_duration and not tw.pos_flag_bad_distance) as pos_twin_card_trips,
        coalesce(sum(tw.pos_base_fare) filter (where tw.pos_payment_type = 1 and not tw.pos_flag_bad_duration and not tw.pos_flag_bad_distance), 0.0) as pos_twin_card_fare,
        coalesce(sum(tw.pos_tips) filter (where tw.pos_payment_type = 1 and not tw.pos_flag_bad_duration and not tw.pos_flag_bad_distance), 0.0) as pos_twin_card_tips
    from {{ ref('int_yellow_twins') }} tw
    inner join zones zp on tw.pu_zone_id = zp.LocationID
    inner join zones zd on tw.do_zone_id = zd.LocationID
    group by 1, 2, 3, 4, 5, 6
),

yellow_mart as (
    select
        y.service,
        y.company,
        y.pickup_date,
        y.pickup_hour,
        y.pu_zone_id,
        y.pu_group,
        y.do_group,
        y.payment_type,
        y.raw_rows - coalesce(nt.neg_twin_rows, 0) as trips_main,
        y.raw_strict_trips - coalesce(pt.pos_twin_strict_trips, 0) as trips_strict,
        y.raw_money_trips - coalesce(pt.pos_twin_money_trips, 0) as money_trips,
        case
            when (y.raw_money_trips - coalesce(pt.pos_twin_money_trips, 0)) > 0
            then y.raw_sum_base_fare - coalesce(pt.pos_twin_base_fare, 0.0)
            else cast(null as double)
        end as sum_base_fare,
        case
            when (y.raw_money_trips - coalesce(pt.pos_twin_money_trips, 0)) > 0
            then y.raw_sum_tips - coalesce(pt.pos_twin_tips, 0.0)
            else cast(null as double)
        end as sum_tips,
        cast(null as double) as sum_driver_pay,
        cast(null as bigint) as sum_trip_seconds,
        case
            when (y.raw_money_trips - coalesce(pt.pos_twin_money_trips, 0)) > 0
            then y.raw_sum_trip_miles - coalesce(pt.pos_twin_trip_miles, 0.0)
            else cast(null as double)
        end as sum_trip_miles,
        y.raw_card_trips - coalesce(pt.pos_twin_card_trips, 0) as card_trips,
        case
            when (y.raw_card_trips - coalesce(pt.pos_twin_card_trips, 0)) > 0
            then y.raw_card_fare - coalesce(pt.pos_twin_card_fare, 0.0)
            else cast(null as double)
        end as card_fare,
        case
            when (y.raw_card_trips - coalesce(pt.pos_twin_card_trips, 0)) > 0
            then y.raw_card_tips - coalesce(pt.pos_twin_card_tips, 0.0)
            else cast(null as double)
        end as card_tips,
        case
            when y.pickup_date >= date '2025-01-01'
            then y.raw_fee_trips - coalesce(nt.neg_twin_fee_trips, 0)
            else cast(null as bigint)
        end as fee_trips
    from yellow_raw_agg y
    left join yellow_neg_twin_agg nt
      on y.pickup_date = nt.pickup_date
     and y.pickup_hour = nt.pickup_hour
     and y.pu_zone_id = nt.pu_zone_id
     and y.pu_group = nt.pu_group
     and y.do_group = nt.do_group
     and y.payment_type is not distinct from nt.payment_type
    left join yellow_pos_twin_agg pt
      on y.pickup_date = pt.pickup_date
     and y.pickup_hour = pt.pickup_hour
     and y.pu_zone_id = pt.pu_zone_id
     and y.pu_group = pt.pu_group
     and y.do_group = pt.do_group
     and y.payment_type is not distinct from pt.payment_type
    where (y.raw_rows - coalesce(nt.neg_twin_rows, 0)) > 0
),

green_mart as (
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
        cast(null as double) as sum_driver_pay,
        cast(null as bigint) as sum_trip_seconds,
        sum(t.trip_miles) filter (where t.base_fare >= 0 and not t.flag_bad_duration and not t.flag_bad_distance) as sum_trip_miles,
        count(*) filter (where t.payment_type = 1 and t.base_fare >= 0 and not t.flag_bad_duration and not t.flag_bad_distance) as card_trips,
        sum(t.base_fare) filter (where t.payment_type = 1 and t.base_fare >= 0 and not t.flag_bad_duration and not t.flag_bad_distance) as card_fare,
        sum(t.tips) filter (where t.payment_type = 1 and t.base_fare >= 0 and not t.flag_bad_duration and not t.flag_bad_distance) as card_tips,
        case
            when cast(t.pickup_at as date) >= date '2025-01-01'
            then count(*) filter (where t.cbd_fee > 0)
            else cast(null as bigint)
        end as fee_trips
    from {{ ref('stg_green') }} t
    inner join zones zp on t.pu_zone_id = zp.LocationID
    inner join zones zd on t.do_zone_id = zd.LocationID
    group by 1, 2, 3, 4, 5, 6, 7, 8
)

select * from yellow_mart
union all
select * from green_mart
union all
select * from {{ ref('int_fhvhv_zone_hour_2023_h1') }}
union all
select * from {{ ref('int_fhvhv_zone_hour_2023_h2') }}
union all
select * from {{ ref('int_fhvhv_zone_hour_2024_h1') }}
union all
select * from {{ ref('int_fhvhv_zone_hour_2024_h2') }}
union all
select * from {{ ref('int_fhvhv_zone_hour_2025_h1') }}
union all
select * from {{ ref('int_fhvhv_zone_hour_2025_h2') }}
