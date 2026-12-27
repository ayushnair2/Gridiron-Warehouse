-- a season a source doesn't cover must be null, and one it covers must not be: a zero there would
-- say "none", which is a different claim. snaps and pressures come out days after the games, so a
-- season in its first week may have none yet: they are required only once the source has the season
select season, 'snaps before 2012' as stat from {{ ref('fct_defender_season') }}
group by season having season < 2012 and count(snaps) > 0
union all
select season, 'snaps missing' from {{ ref('fct_defender_season') }}
group by season having count(snaps) = 0 and season in (select season from {{ ref('stg_snap_counts') }})
union all
select season, 'no snap counts for a season before the latest' from {{ ref('fct_defender_season') }}
group by season having count(snaps) = 0 and season between 2012 and (select max(season) - 1 from {{ ref('fct_defender_season') }})
union all
select season, 'tackles for loss' from {{ ref('fct_defender_season') }}
group by season having (season not between 2003 and 2011) <> (coalesce(sum(tackles_for_loss), 0) > 0)
union all
select season, 'tackles for loss recorded as zero' from {{ ref('fct_defender_season') }}
group by season having season between 2003 and 2011 and count(tackles_for_loss) > 0
union all
select season, 'QB hits' from {{ ref('fct_defender_season') }}
group by season having (season not between 2003 and 2005) <> (coalesce(sum(qb_hits), 0) > 0)
union all
select season, 'QB hits recorded as zero' from {{ ref('fct_defender_season') }}
group by season having season between 2003 and 2005 and count(qb_hits) > 0
union all
select season, 'pressures before 2018' from {{ ref('fct_defender_season') }}
group by season having season < 2018 and count(pressures) > 0
union all
select season, 'pressures missing' from {{ ref('fct_defender_season') }}
group by season having count(pressures) = 0 and season in (select season from {{ ref('stg_pfr_defense') }})
union all
select season, 'no pressures for a season before the latest' from {{ ref('fct_defender_season') }}
group by season having count(pressures) = 0 and season between 2018 and (select max(season) - 1 from {{ ref('fct_defender_season') }})
