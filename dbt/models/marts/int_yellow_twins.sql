with neg_keys as (
    select
        vendor_id,
        pickup_at,
        dropoff_at,
        pu_zone_id,
        do_zone_id,
        abs(base_fare) as abs_fare
    from {{ ref('stg_yellow') }}
    where base_fare < 0
      and vendor_id is not null
    group by 1, 2, 3, 4, 5, 6
),

pos_cand as (
    select
        y.file_month,
        y.vendor_id,
        y.pickup_at,
        y.dropoff_at,
        y.pu_zone_id,
        y.do_zone_id,
        y.payment_type,
        y.base_fare,
        y.tips,
        y.trip_miles,
        y.cbd_fee,
        y.flag_bad_duration,
        y.flag_bad_distance,
        y.base_fare as abs_fare,
        row_number() over (
            partition by
                y.vendor_id,
                y.pickup_at,
                y.dropoff_at,
                y.pu_zone_id,
                y.do_zone_id,
                y.base_fare
            order by
                y.file_month,
                y.payment_type nulls last,
                y.trip_miles nulls last,
                y.tips nulls last,
                y.cbd_fee nulls last
        ) as rn
    from {{ ref('stg_yellow') }} y
    inner join neg_keys nk
      on y.vendor_id = nk.vendor_id
     and y.pickup_at = nk.pickup_at
     and y.dropoff_at is not distinct from nk.dropoff_at
     and y.pu_zone_id = nk.pu_zone_id
     and y.do_zone_id = nk.do_zone_id
     and y.base_fare = nk.abs_fare
    where y.base_fare > 0
),

pos_keys as (
    select distinct
        vendor_id,
        pickup_at,
        dropoff_at,
        pu_zone_id,
        do_zone_id,
        abs_fare
    from pos_cand
),

neg_cand as (
    select
        y.file_month,
        y.vendor_id,
        y.pickup_at,
        y.dropoff_at,
        y.pu_zone_id,
        y.do_zone_id,
        y.payment_type,
        y.base_fare,
        y.tips,
        y.trip_miles,
        y.cbd_fee,
        y.flag_bad_duration,
        y.flag_bad_distance,
        abs(y.base_fare) as abs_fare,
        row_number() over (
            partition by
                y.vendor_id,
                y.pickup_at,
                y.dropoff_at,
                y.pu_zone_id,
                y.do_zone_id,
                abs(y.base_fare)
            order by
                y.file_month,
                y.payment_type nulls last,
                y.trip_miles nulls last,
                y.tips nulls last,
                y.cbd_fee nulls last
        ) as rn
    from {{ ref('stg_yellow') }} y
    inner join pos_keys pk
      on y.vendor_id = pk.vendor_id
     and y.pickup_at = pk.pickup_at
     and y.dropoff_at is not distinct from pk.dropoff_at
     and y.pu_zone_id = pk.pu_zone_id
     and y.do_zone_id = pk.do_zone_id
     and abs(y.base_fare) = pk.abs_fare
    where y.base_fare < 0
)

select
    n.vendor_id,
    n.pickup_at,
    n.dropoff_at,
    n.pu_zone_id,
    n.do_zone_id,
    n.abs_fare,
    n.rn,
    n.file_month as neg_file_month,
    n.payment_type as neg_payment_type,
    n.base_fare as neg_base_fare,
    n.tips as neg_tips,
    n.trip_miles as neg_trip_miles,
    n.cbd_fee as neg_cbd_fee,
    n.flag_bad_duration as neg_flag_bad_duration,
    n.flag_bad_distance as neg_flag_bad_distance,
    p.file_month as pos_file_month,
    p.payment_type as pos_payment_type,
    p.base_fare as pos_base_fare,
    p.tips as pos_tips,
    p.trip_miles as pos_trip_miles,
    p.cbd_fee as pos_cbd_fee,
    p.flag_bad_duration as pos_flag_bad_duration,
    p.flag_bad_distance as pos_flag_bad_distance
from neg_cand n
inner join pos_cand p
  on n.vendor_id = p.vendor_id
 and n.pickup_at = p.pickup_at
 and n.dropoff_at is not distinct from p.dropoff_at
 and n.pu_zone_id = p.pu_zone_id
 and n.do_zone_id = p.do_zone_id
 and n.abs_fare = p.abs_fare
 and n.rn = p.rn
