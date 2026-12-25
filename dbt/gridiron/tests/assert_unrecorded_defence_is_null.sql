-- a season a source doesn't cover must be null, and one it covers must not be: a zero there would
-- say "none", which is a different claim
select season, 'snaps' as stat from {{ ref('fct_defender_season') }}
group by season having (season >= 2012) <> (count(snaps) > 0)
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
select season, 'pressures' from {{ ref('fct_defender_season') }}
group by season having (season >= 2018) <> (count(pressures) > 0)
