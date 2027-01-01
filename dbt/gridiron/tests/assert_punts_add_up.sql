-- net yards follow the official definition, and a punt ends one way: returned, fair caught,
-- downed, out of bounds or a touchback. about one game in 800 has a punt with no end recorded,
-- so the ends may fall short of the punts and never pass them
select *
from {{ ref('fct_punter_game') }}
where net_yards <> punt_yards - return_yards_allowed - 20 * touchbacks
   or punts_returned + fair_catches + downed + out_of_bounds + touchbacks > punts
   or inside_20 + touchbacks > punts
   or return_tds_allowed > punts_returned
