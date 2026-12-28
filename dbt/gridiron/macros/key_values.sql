{# one row's named values, nulls left out, and a join that turns them into rows with columns
   s.key and s.value #}
{% macro key_values(pairs) -%}{{ return(adapter.dispatch('key_values')(pairs)) }}{%- endmacro %}

{% macro snowflake__key_values(pairs) -%}
    object_construct({% for k, v in pairs.items() %}'{{ k }}', {{ v }}{{ ', ' if not loop.last }}{% endfor %})
{%- endmacro %}

{% macro duckdb__key_values(pairs) -%}
    list_filter([{% for k, v in pairs.items() %}{'key': '{{ k }}', 'value': {{ v }}}{{ ', ' if not loop.last }}{% endfor %}], lambda x: x.value is not null)
{%- endmacro %}

{% macro each_key_value(column, alias) -%}{{ return(adapter.dispatch('each_key_value')(column, alias)) }}{%- endmacro %}

{% macro snowflake__each_key_value(column, alias) -%}, lateral flatten(input => {{ column }}) {{ alias }}{%- endmacro %}

{% macro duckdb__each_key_value(column, alias) -%}cross join unnest({{ column }}) as u({{ alias }}){%- endmacro %}
