{# 1999-2000 play-by-play has a few placeholder ids ('0', 'XX-0000001') shared by different
   people. null them, so no fact is credited to a player who doesn't exist #}
{% macro real_player_id(column) -%}
    iff(regexp_like({{ column }}, '00-[0-9]{7}'), {{ column }}, null)
{%- endmacro %}
