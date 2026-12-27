{# blocked field goals between two distances, from nflverse's "45;51" list #}
{% macro kicks_blocked(low, high) -%}
    coalesce(array_size(filter(split(fg_blocked_list, ';'), d -> d::int between {{ low }} and {{ high }})), 0)
{%- endmacro %}
