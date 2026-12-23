with raw as (
    select
        *,
        regexp_extract(filename, '(\d{4}-\d{2})\.parquet$', 1) as file_month
    from {{ read_tlc_raw('fhvhv') }}
)

select
    cast('fhvhv' as varchar) as service,
    cast(null as integer) as vendor_id,
    cast(
        case hvfhs_license_num
            when 'HV0002' then 'Juno'
            when 'HV0003' then 'Uber'
            when 'HV0004' then 'Via'
            when 'HV0005' then 'Lyft'
            else hvfhs_license_num
        end as varchar
    ) as company,
    cast(file_month as varchar) as file_month,
    cast(pickup_datetime as timestamp) as pickup_at,
    cast(dropoff_datetime as timestamp) as dropoff_at,
    cast(PULocationID as integer) as pu_zone_id,
    cast(DOLocationID as integer) as do_zone_id,
    cast(trip_miles as double) as trip_miles,
    cast(trip_time as bigint) as trip_seconds,
    cast(base_passenger_fare as double) as base_fare,
    cast(tips as double) as tips,
    cast(driver_pay as double) as driver_pay,
    cast(null as bigint) as payment_type,
    cast(cbd_congestion_fee as double) as cbd_fee,
    coalesce(trip_time <= 0 or trip_time > 21600, true) as flag_bad_duration,
    coalesce(trip_miles < 0 or trip_miles > 200, false) as flag_bad_distance,
    coalesce(base_passenger_fare < 0, false) as flag_negative_fare
from raw
where pickup_datetime is not null
  and strftime(pickup_datetime, '%Y-%m') = file_month
  and PULocationID is not null
  and DOLocationID is not null
