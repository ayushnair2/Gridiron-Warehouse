{# draft picks use Pro Football Reference's codes, where the same letters meant another
   franchise in earlier years: STL was the Cardinals to 1987, HOU the Oilers to 1996 and BAL
   the Colts to 1983. returns the franchise's current code #}
{% macro draft_franchise(team, season) -%}
    case
        when {{ team }} = 'STL' and {{ season }} <= 1987 then 'ARI'
        when {{ team }} = 'HOU' and {{ season }} <= 1996 then 'TEN'
        when {{ team }} = 'BAL' and {{ season }} <= 1983 then 'IND'
        when {{ team }} = 'PHO' then 'ARI'
        when {{ team }} in ('RAM', 'LAR', 'STL') then 'LA'
        when {{ team }} in ('RAI', 'OAK', 'LVR') then 'LV'
        when {{ team }} = 'SDG' then 'LAC'
        when {{ team }} = 'GNB' then 'GB'
        when {{ team }} = 'KAN' then 'KC'
        when {{ team }} = 'NOR' then 'NO'
        when {{ team }} = 'NWE' then 'NE'
        when {{ team }} = 'SFO' then 'SF'
        when {{ team }} = 'TAM' then 'TB'
        else {{ team }}
    end
{%- endmacro %}
