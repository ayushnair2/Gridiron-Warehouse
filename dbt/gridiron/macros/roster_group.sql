{# the position group of anyone on a roster, blockers and specialists included #}
{% macro roster_group(position) -%}
    case
        when {{ position }} in ('QB', 'WR', 'TE', 'K', 'P', 'LS') then {{ position }}
        when {{ position }} in ('RB', 'FB', 'HB') then 'RB'
        when {{ position }} in ('OL', 'T', 'G', 'C', 'OT', 'OG') then 'OL'
        else coalesce({{ defence_group(position) }}, 'Other')
    end
{%- endmacro %}
