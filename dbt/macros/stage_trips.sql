{% macro read_tlc_raw(service) -%}
    {% if var('dev_mode', false) %}
    read_parquet(
        [
            'data/raw/{{ service }}_tripdata_2024-01.parquet',
            'data/raw/{{ service }}_tripdata_2025-01.parquet'
        ],
        union_by_name = true,
        filename = true
    )
    {% else %}
    read_parquet(
        'data/raw/{{ service }}_tripdata_202*-*.parquet',
        union_by_name = true,
        filename = true
    )
    {% endif %}
{%- endmacro %}
