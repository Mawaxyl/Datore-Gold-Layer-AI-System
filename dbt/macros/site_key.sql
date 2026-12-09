{# A site code reduced to letters and digits, so "hpt 01", "HPT-01 " and "Hpt01" all match. #}
{% macro site_key(expr) -%}
regexp_replace(upper(coalesce({{ expr }}, '')), '[^A-Z0-9]', '', 'g')
{%- endmacro %}
