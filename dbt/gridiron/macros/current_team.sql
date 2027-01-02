{# rosters and schedules carry the team code of their season (and 2002-2015 rosters use
   gsis codes); play-by-play already uses current codes. one mapping, so every mart joins #}
{% macro current_team(column) -%}
    case {{ column }}
        when 'ARZ' then 'ARI'
        when 'AZ' then 'ARI'
        when 'BLT' then 'BAL'
        when 'CLV' then 'CLE'
        when 'HST' then 'HOU'
        when 'JAC' then 'JAX'
        when 'SL' then 'LA'
        when 'STL' then 'LA'
        when 'LAR' then 'LA'
        when 'OAK' then 'LV'
        when 'SD' then 'LAC'
        else {{ column }}
    end
{%- endmacro %}
