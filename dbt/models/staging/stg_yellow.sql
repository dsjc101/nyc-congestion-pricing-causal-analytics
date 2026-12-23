with raw as (
    select
        *,
        regexp_extract(filename, '(\d{4}-\d{2})\.parquet$', 1) as file_month
    from {{ read_tlc_raw('yellow') }}
)

select
    cast('yellow' as varchar) as service,
    cast(VendorID as integer) as vendor_id,
    cast(null as varchar) as company,
    cast(file_month as varchar) as file_month,
    cast(tpep_pickup_datetime as timestamp) as pickup_at,
    cast(tpep_dropoff_datetime as timestamp) as dropoff_at,
    cast(PULocationID as integer) as pu_zone_id,
    cast(DOLocationID as integer) as do_zone_id,
    cast(trip_distance as double) as trip_miles,
    cast(null as bigint) as trip_seconds,
    cast(fare_amount as double) as base_fare,
    cast(tip_amount as double) as tips,
    cast(null as double) as driver_pay,
    cast(payment_type as bigint) as payment_type,
    cast(cbd_congestion_fee as double) as cbd_fee,
    coalesce(
        date_diff('second', tpep_pickup_datetime, tpep_dropoff_datetime) <= 0
        or date_diff('second', tpep_pickup_datetime, tpep_dropoff_datetime) > 21600,
        true
    ) as flag_bad_duration,
    coalesce(trip_distance < 0 or trip_distance > 200, false) as flag_bad_distance,
    coalesce(fare_amount < 0, false) as flag_negative_fare
from raw
where tpep_pickup_datetime is not null
  and strftime(tpep_pickup_datetime, '%Y-%m') = file_month
  and PULocationID is not null
  and DOLocationID is not null
