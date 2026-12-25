-- Pro Football Reference's career totals for players drafted since 1999, whose whole careers are
-- in the data. interceptions agree almost exactly; sacks were re-scored more often in old
-- seasons. both must stay within 1% in total
with careers as (

    select player_id, sum(sacks) as sacks, sum(interceptions) as interceptions
    from {{ ref('fct_defender_game') }}
    where season_type = 'REG'
    group by 1

),

compared as (

    select sum(c.sacks) as sacks, sum(d.def_sacks) as pfr_sacks,
           sum(iff(d.def_ints is not null, c.interceptions, 0)) as interceptions, sum(d.def_ints) as pfr_interceptions
    from {{ source('nflverse', 'draft_picks') }} d
    join careers c on c.player_id = d.gsis_id
    where d.season >= 1999

)

select * from compared
where abs(sacks / pfr_sacks - 1) > 0.01 or abs(interceptions / pfr_interceptions - 1) > 0.01
