{# blocked field goals between two distances, from nflverse's "45;51" list #}
{% macro kicks_blocked(low, high) -%}{{ return(adapter.dispatch('kicks_blocked')(low, high)) }}{%- endmacro %}

{% macro snowflake__kicks_blocked(low, high) -%}
    coalesce(array_size(filter(split(fg_blocked_list, ';'), d -> d::int between {{ low }} and {{ high }})), 0)
{%- endmacro %}

{% macro duckdb__kicks_blocked(low, high) -%}
    coalesce(len(list_filter(split(fg_blocked_list, ';'), lambda d: d::int between {{ low }} and {{ high }})), 0)
{%- endmacro %}
