-- every pick since 1980 with the career so far, and how that compares with the pick's slot.
-- career_value is Pro Football Reference's weighted Approximate Value: one number for every
-- position, which counting stats can't give a tackle and a quarterback.
-- a 2023 pick has had less time than a 2010 one, so the expectation is built inside the class:
-- a slot's usual share of its class's total value, times this class's total so far
with picks as (

    select
        d.*,
        coalesce(career_value, 0) as value,
        sum(coalesce(career_value, 0)) over (partition by season) as class_value
    from {{ ref('stg_draft_picks') }} d

),

slots as (

    select pick, avg(value / nullif(class_value, 0)) as share, count(*) as classes
    from picks
    -- classes with at least five seasons behind them
    where season <= (select max(season) from {{ ref('dim_game') }} where is_played) - 5
    group by 1

),

-- averaged with the slots either side, up to three. the window narrows to nothing at the first
-- pick, where the curve is steepest and a one-sided average would set the bar too low
smoothed as (

    select a.pick, sum(b.share * b.classes) / sum(b.classes) as share
    from slots a
    join slots b on abs(a.pick - b.pick) <= least(a.pick - 1, 3)
    group by 1

)

select
    p.season,
    p.round,
    p.pick,
    p.team,
    p.player_id,
    p.player_name,
    p.position,
    case
        when p.position in ('T', 'G', 'C', 'OL', 'OT', 'OG', 'LS') then 'OL'
        when p.position in ('RB', 'FB', 'HB') then 'RB'
        when p.position in ('K', 'P', 'KR') then 'ST'
        when p.position in ('QB', 'WR', 'TE') then p.position
        else {{ defence_group('p.position') }}
    end as position_group,
    p.college,
    p.hall_of_fame,
    p.all_pros,
    p.pro_bowls,
    p.seasons_started,
    p.games,
    p.last_season,
    p.career_value,
    -- too early to say anything for the last two classes
    iff(p.season <= (select max(season) from {{ ref('dim_game') }} where is_played) - 2,
        s.share * p.class_value, null) as slot_value
from picks p
left join smoothed s using (pick)
