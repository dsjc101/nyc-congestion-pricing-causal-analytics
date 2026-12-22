select
    cast("LocationID" as integer) as LocationID,
    cast(borough as varchar) as borough,
    cast(zone as varchar) as zone,
    cast(approved as varchar) as zone_group
from read_csv('docs/zone_classification.csv', header = true, auto_detect = true)
