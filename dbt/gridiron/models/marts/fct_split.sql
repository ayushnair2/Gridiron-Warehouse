-- plays by situation, regular season: down, distance, red zone, quarter and score, for
-- players (as passer, rusher or receiver) and teams (offence and defence), plus a
-- 'LEAGUE' row per role to compare them with (every play, not only listed players). every row
-- carries its play count, because most splits are small samples.
-- spikes and kneels are not situational plays, so a passer's or rusher's plays here can be
-- a few below the season's dropbacks or carries. a player-role needs 20 plays in the season to be listed at all
with plays as (

    select
        season,
        posteam,
        defteam,
        passer_player_id,
        rusher_player_id,
        receiver_player_id,
        pass_attempt,
        rush_attempt,
        sack,
        complete_pass,
        yards_gained,
        iff(pass_touchdown = 1 or rush_touchdown = 1, 1, 0) as touchdown,
        interception,
        first_down,
        epa,
        success,
        {{ key_values({
            'down': "case when down between 1 and 4 then down::int::varchar end",
            'distance': "case
                when down is null then null
                when ydstogo <= 3 then 'short'
                when ydstogo <= 6 then 'medium'
                else 'long'
            end",
            'red_zone': "case when yardline_100 is null then null
                when yardline_100 <= 20 then 'inside 20' else 'outside 20' end",
            'quarter': "case when qtr <= 4 then qtr::int::varchar when qtr > 4 then 'OT' end",
            'score': "case
                when score_differential is null then null
                when abs(score_differential) <= 8 then 'within 8'
                when score_differential > 8 then 'ahead by 9+'
                else 'behind by 9+'
            end",
        }) }} as situations
    from {{ ref('stg_pbp') }}
    where season_type = 'REG'
      and play_type in ('pass', 'run')
      and posteam is not null
      and coalesce(two_point_attempt, 0) = 0

),

entities as (

    select 'player' as entity, 'passing' as role, passer_player_id as entity_id, plays.*
    from plays where passer_player_id is not null
    union all
    select 'player', 'rushing', rusher_player_id, plays.*
    from plays where rusher_player_id is not null
    union all
    select 'player', 'receiving', receiver_player_id, plays.*
    from plays where receiver_player_id is not null
    union all
    select 'team', 'offence', posteam, plays.* from plays
    union all
    select 'team', 'defence', defteam, plays.* from plays

),

listed as (

    select *
    from entities
    qualify entity = 'team' or count(*) over (partition by role, entity_id, season) >= 20

    union all

    select * replace ('LEAGUE' as entity_id)
    from entities

),

by_situation as (

    -- key_values leaves out null values, so a play counts only where the
    -- situation is known
    select
        entity, role, entity_id, season,
        s.key::varchar as split,
        -- score_differential is from the side with the ball: a defence's own lead is the reverse
        case
            when role = 'defence' and s.value::varchar = 'ahead by 9+' then 'behind by 9+'
            when role = 'defence' and s.value::varchar = 'behind by 9+' then 'ahead by 9+'
            else s.value::varchar
        end as value,
        listed.*exclude (entity, role, entity_id, season, situations)
    from listed {{ each_key_value('situations', 's') }}

)

select
    entity,
    role,
    entity_id,
    season,
    split,
    value,
    count(*) as plays,
    sum(epa) as epa,
    sum(success) as successes,
    sum(yards_gained) as yards,
    sum(touchdown) as touchdowns,
    sum(first_down) as first_downs,
    sum(iff(pass_attempt = 1 and sack = 0, 1, 0)) as pass_attempts,
    sum(complete_pass) as completions,
    sum(interception) as interceptions,
    sum(sack) as sacks
from by_situation
group by 1, 2, 3, 4, 5, 6
