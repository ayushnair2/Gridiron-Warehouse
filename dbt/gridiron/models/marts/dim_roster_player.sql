-- one row per player ever on a roster since 1999: who they are and where they were drafted.
-- career_games and seasons_started are Pro Football Reference's, which nflverse has for drafted
-- players only. no source loaded here counts starts game by game, so the number of seasons as the
-- main starter at a position is the nearest thing
with careers as (

    select
        player_id,
        min(season) as first_season,
        max(season) as last_season,
        max_by(last_team, season) as last_team,
        -- the latest season that gives one
        max_by(position, iff(position is null, null, season)) as position
    from {{ ref('fct_roster_season') }}
    group by 1

),

-- rosters carry the drafting club from 2002 on. a player whose only rosters are older, and who is
-- in no list of picks, can't be called undrafted
clubs as (

    select gsis_id as player_id, max({{ current_team('draft_club') }}) as draft_club, max(entry_year) as entry_year
    from {{ ref('stg_rosters') }}
    where gsis_id is not null
    group by 1

),

-- about one pick in ten from 1999 to 2007 has no player id, always someone who never played in a
-- game. they are matched on the name, if picked at most two years before the first season
picks as (

    select
        coalesce(d.player_id, p.gsis_id) as matched_id,
        d.season,
        d.round,
        d.pick,
        d.team,
        d.games,
        d.seasons_started
    from {{ ref('stg_draft_picks') }} d
    left join {{ ref('stg_players') }} p
        on d.player_id is null
        and p.draft_year is null
        and translate(lower(d.player_name), ' .-''', '') = translate(lower(p.display_name), ' .-''', '')
        and d.season between p.rookie_season - 2 and p.rookie_season
    where coalesce(d.player_id, p.gsis_id) is not null
    -- someone drafted twice, who didn't sign the first time, counts from the second
    qualify row_number() over (partition by matched_id order by d.season desc) = 1

)

select
    c.player_id,
    p.player_name,
    c.position,
    {{ roster_group('c.position') }} as position_group,
    c.last_team,
    c.first_season,
    c.last_season,
    p.birth_date,
    p.height,
    -- a few rosters hold 0 or 18
    iff(p.weight >= 100, p.weight, null) as weight,
    replace(iff(p.college in ('NA', ''), null, p.college), '&amp;', '&') as college,
    case
        when k.pick is not null or n.draft_year is not null or u.draft_club is not null then 'Drafted'
        when u.entry_year is not null then 'Undrafted'
    end as draft_status,
    coalesce(k.season, n.draft_year, iff(u.draft_club is not null, u.entry_year, null)) as draft_year,
    -- supplemental picks are in no list of picks; nflverse's players table has the round of most
    coalesce(k.round, n.draft_round) as draft_round,
    k.pick as draft_pick,
    coalesce(k.team, n.draft_team, u.draft_club) as draft_team,
    -- null for a pick without a career line: it usually means the player never appeared in a game,
    -- but for a few in their first weeks it only means the line isn't there yet
    k.games as career_games,
    iff(k.games is null, null, k.seasons_started) as seasons_started
from careers c
join {{ ref('dim_player') }} p using (player_id)
join clubs u using (player_id)
left join {{ ref('stg_players') }} n on n.gsis_id = c.player_id
left join picks k on k.matched_id = c.player_id
