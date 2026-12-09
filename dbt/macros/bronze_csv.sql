{# Bronze: land a standard file exactly as written (every column as text), plus lineage columns.
   The original uploads are kept untouched by the app; these are their mapped standard versions. #}
{% macro bronze_csv(file_name) -%}
select
    *,
    '{{ var("client_id") }}' as client_id,
    '{{ file_name }}'        as _source_file,
    current_timestamp        as _loaded_at
from read_csv('{{ var("raw_path") }}/{{ file_name }}', header = true, all_varchar = true, normalize_names = true)
{%- endmacro %}
