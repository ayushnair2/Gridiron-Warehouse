{# text values joined with "/" in the order of another column #}
{% macro list_in_order(column, order) -%}{{ return(adapter.dispatch('list_in_order')(column, order)) }}{%- endmacro %}

{% macro snowflake__list_in_order(column, order) -%}listagg({{ column }}, '/') within group (order by {{ order }}){%- endmacro %}

{% macro duckdb__list_in_order(column, order) -%}string_agg({{ column }}, '/' order by {{ order }}){%- endmacro %}
