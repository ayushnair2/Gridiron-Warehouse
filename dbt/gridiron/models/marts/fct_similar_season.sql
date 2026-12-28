-- the ten most similar seasons at the same position, for every qualified season.
--   who:      seasons that meet the NFL qualifier for the position (14 attempts, 6.25
--             carries or 1.875 receptions per team game)
--   compared: per-game volume and efficiency columns that exist in every season since 1999
--   scale:    each column as standard deviations from that season's qualified average at
--             the position, so 4,000 yards in 2003 isn't read as 4,000 yards in 2023
--   distance: root mean square of the gaps; 0 is identical, 1 means one standard
--             deviation apart on a typical column
with seasons as (

    select
        player_id,
        season,
        case
            when position = 'QB' then 'QB'
            when position in ('RB', 'FB', 'HB') then 'RB'
            when position in ('WR', 'TE') then position
        end as position_group,
        games,
        team_games,
        dropbacks,
        dropbacks - sacks as attempts,
        completions, passing_yards, passing_tds, interceptions, sacks, passing_epa,
        carries, rushing_yards, rushing_tds, rushing_epa,
        targets, receptions, receiving_yards, receiving_tds, receiving_epa
    from {{ ref('fct_player_season') }}

),

metrics as (

    select
        player_id, season, position_group,
        {{ key_values({
            'attempts_pg': "attempts / games",
            'completion_rate': "completions / nullif(attempts, 0)",
            'yards_per_attempt': "passing_yards / nullif(attempts, 0)",
            'td_rate': "passing_tds / nullif(attempts, 0)",
            'int_rate': "interceptions / nullif(attempts, 0)",
            'sack_rate': "sacks / nullif(dropbacks, 0)",
            'epa_per_dropback': "passing_epa / nullif(dropbacks, 0)",
            'rush_yards_pg': "rushing_yards / games",
        }) }} as m
    from seasons
    where position_group = 'QB' and attempts >= 14 * team_games

    union all

    select
        player_id, season, position_group,
        {{ key_values({
            'carries_pg': "carries / games",
            'yards_per_carry': "rushing_yards / nullif(carries, 0)",
            'rush_td_pg': "rushing_tds / games",
            'epa_per_carry': "rushing_epa / nullif(carries, 0)",
            'targets_pg': "targets / games",
            'receiving_yards_pg': "receiving_yards / games",
        }) }}
    from seasons
    where position_group = 'RB' and carries >= 6.25 * team_games

    union all

    select
        player_id, season, position_group,
        {{ key_values({
            'targets_pg': "targets / games",
            'catch_rate': "receptions / nullif(targets, 0)",
            'yards_per_target': "receiving_yards / nullif(targets, 0)",
            'receiving_yards_pg': "receiving_yards / games",
            'td_pg': "receiving_tds / games",
            'epa_per_target': "receiving_epa / nullif(targets, 0)",
        }) }}
    from seasons
    where position_group in ('WR', 'TE') and receptions >= 1.875 * team_games

),

scaled as (

    select
        player_id,
        season,
        position_group,
        f.key::varchar as metric,
        (f.value::double - avg(f.value::double) over (partition by position_group, season, f.key))
            / nullif(stddev(f.value::double) over (partition by position_group, season, f.key), 0) as z
    from metrics {{ each_key_value('m', 'f') }}

),

pairs as (

    select
        a.position_group,
        a.player_id,
        a.season,
        b.player_id as similar_player_id,
        b.season as similar_season,
        sqrt(avg(square(a.z - b.z))) as distance
    from scaled a
    join scaled b
        on a.position_group = b.position_group
        and a.metric = b.metric
        and a.player_id <> b.player_id
    group by 1, 2, 3, 4, 5

)

select
    position_group,
    player_id,
    season,
    row_number() over (
        partition by player_id, season
        order by distance, similar_player_id, similar_season
    ) as similarity_rank,
    similar_player_id,
    similar_season,
    distance
from pairs
qualify similarity_rank <= 10
