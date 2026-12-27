{# the group a defender is ranked in. rosters name positions differently by team and year #}
{% macro defence_group(position) -%}
    case
        when {{ position }} in ('DE', 'DT', 'NT', 'DL') then 'DL'
        when {{ position }} in ('LB', 'ILB', 'OLB', 'MLB') then 'LB'
        when {{ position }} in ('CB', 'S', 'SS', 'FS', 'SAF', 'DB') then 'DB'
    end
{%- endmacro %}
