"""A player's throws on a field: depth by direction, against the league's in the same zones.

Works on the passing_zones frame (one row per role, player and zone; 'LEAGUE' rows hold
the league totals), so it is tested without a warehouse. Every number is a total over a
total; shading only ever repeats a difference that is printed in the same zone.
"""

from html import escape

import pandas as pd
import streamlit as st

import components as ui
import theme

FIRST_SEASON = 2006
NAMES = {"passer": "Passing map", "receiver": "Target map"}
DEPTHS = [("deep", "Deep", "20+ yards"), ("medium", "Medium", "10–19 yards"),
          ("short", "Short", "0–9 yards"), ("behind", "Behind", "the line")]
DIRECTIONS = ["left", "middle", "right"]
SHADE_FLOOR = 10  # throws in a zone; below this one completion moves the rate too far to colour
CALL_FLOOR = 25  # throws before a zone's rate is worth calling a player's strongest or weakest

# measure -> (label, half-width of the neutral step, start of the strong step, format of the
# difference). The steps sit near the 30th/70th and 10th/90th percentiles of qualified
# passers' zones since 2006, so the strong colours mark roughly one zone in five
MEASURES = {
    "epa": ("EPA per attempt", 0.10, 0.35, "+.2f"),
    "cmp": ("Completion %", 4.0, 12.0, "+.0f"),
    "share": ("Share of throws", 1.0, 3.0, "+.1f"),
}

CSS = f"""<style>
/* sidelines, a yard line between depths, and a tick for each yard between the zones */
.gw-field {{ display: grid; grid-template-columns: 11ch repeat(3, minmax(0, 1fr)); margin: 10px 0 12px; color: {theme.TEXT};
  font-size: {theme.FS['sm']}px; }}
.gw-field .dir {{ text-align: center; font-size: {theme.FS['sm']}px; color: {theme.TEXT_2}; padding-bottom: 4px; }}
.gw-field .depth {{ font-size: {theme.FS['xs']}px; line-height: 1.5; color: {theme.TEXT_2}; align-self: center; }}
.gw-field .depth b {{ display: block; font-size: {theme.FS['lg']}px; line-height: 1.3; color: {theme.TEXT}; }}
.gw-field .yard {{ grid-column: 1 / -1; display: grid; grid-template-columns: 11ch 1fr; align-items: center; height: 20px;
  color: {theme.TEXT_2}; }}
.gw-field .yard span {{ font-size: {theme.FS['xs']}px; }}
.gw-field .yard::after {{ content: ""; height: 100%; box-sizing: border-box; border: solid {theme.TEXT}; border-width: 0 3px;
  background: linear-gradient({theme.TEXT_2} 0 0) center / 100% 1px no-repeat; }}
.gw-field .yard.los {{ color: {theme.TEXT}; font-weight: 700; height: 26px; }}
.gw-field .yard.los::after {{ background: linear-gradient({theme.TEXT} 0 0) center / 100% 5px no-repeat; }}
.gw-field .cell {{ padding: 0 9px; background: repeating-linear-gradient({theme.AXIS} 0 1px, transparent 1px 10%) right / 6px 100% no-repeat; }}
.gw-field .cell.left {{ border-left: 3px solid {theme.TEXT}; }}
.gw-field .cell.right {{ border-right: 3px solid {theme.TEXT}; background: none; }}
.gw-zone {{ display: grid; grid-template-columns: 1fr auto; gap: 0 12px; align-items: center; height: 100%; min-height: 96px;
  box-sizing: border-box; padding: 8px 14px; border: 1px solid transparent; color: {theme.PCT_TEXT}; }}
.gw-zone.few {{ border: 1px dashed {theme.AXIS}; color: {theme.TEXT_2}; }}
.gw-zone b {{ display: block; font-size: {theme.FS['xxl']}px; line-height: 1.1; letter-spacing: -.02em; white-space: nowrap; }}
.gw-zone small {{ font-size: {theme.FS['xs']}px; white-space: nowrap; }}
.gw-zone > .figs {{ display: grid; grid-template-columns: auto auto; gap: 0 1ch; font-size: {theme.FS['xs']}px; line-height: 1.5;
  white-space: nowrap; }}
.gw-zone i {{ font-style: normal; text-align: right; }}
.gw-zone .on {{ font-weight: 700; }}
.gw-read {{ display: grid; gap: 14px; padding: 12px 0 14px; }}
.gw-read small {{ display: block; font-size: {theme.FS['xs']}px; color: {theme.TEXT_2}; }}
.gw-read b {{ display: block; font-size: {theme.FS['xl']}px; line-height: 1.3; }}
.gw-read ul {{ list-style: none; margin: 4px 0 0 !important; padding: 0 !important; }}
.gw-read li {{ margin: 0 !important; padding: 0 !important; line-height: 1.7; font-size: {theme.FS['sm']}px; }}
.gw-read li i {{ display: inline-block; box-sizing: border-box; width: 28px; height: 14px; margin-right: 1.2ch; vertical-align: -2px; }}
.gw-read li i.few {{ border: 1px dashed {theme.AXIS}; }}
@media (max-width: 640px) {{
  .gw-field {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
  .gw-field .corner {{ display: none; }}
  .gw-field .depth {{ grid-column: 1 / -1; padding: 2px 0 4px; border: solid {theme.TEXT}; border-width: 0 3px; padding-left: 7px; }}
  .gw-field .depth b {{ display: inline; font-size: {theme.FS['sm']}px; }}
  .gw-field .yard {{ grid-template-columns: 1fr; height: 11px; }} .gw-field .yard span {{ display: none; }}
  .gw-field .yard.los {{ height: 16px; }}
  .gw-field .cell {{ padding: 0 5px; background-size: 3px 100%; }}
  .gw-zone {{ grid-template-columns: 1fr; padding: 7px 6px; min-height: 0; }}
  .gw-zone.few {{ padding-inline: 5px; }}
  .gw-zone b {{ font-size: {theme.FS['xl']}px; }}
  .gw-zone > .figs {{ display: block; margin-top: 4px; }} .gw-zone i {{ margin-right: 1ch; }}
  .gw-zone span::after {{ content: "\\A"; white-space: pre; }}
  .gw-zone .more {{ display: none; }}
}}
</style>"""


def compare(zones: pd.DataFrame, role: str, player_id: str) -> tuple[pd.DataFrame, int]:
    """The twelve zones with the player's rates and the gaps to the league, and how many
    of the player's throws had no zone. Shares are of throws with a recorded zone."""
    grid = pd.MultiIndex.from_product([[d for d, _, _ in DEPTHS], DIRECTIONS], names=["depth", "direction"])
    side = zones[zones["role"] == role]
    parts, unknown = {}, 0
    for name, who in [("player", player_id), ("league", "LEAGUE")]:
        z = side[side["player_id"] == who]
        if name == "player":
            unknown = int(z.loc[z["depth"] == "unknown", "attempts"].sum())
        # a zone with no row is a real zero: the throws were charted, none went there
        z = z.set_index(["depth", "direction"])[["attempts", "completions", "epa"]].astype(float).reindex(grid).fillna(0)
        n = z["attempts"].where(z["attempts"] > 0)
        parts[name] = pd.DataFrame({"attempts": z["attempts"], "epa": z["epa"] / n, "cmp": 100 * z["completions"] / n,
                                    "share": 100 * z["attempts"] / (z["attempts"].sum() or float("nan"))})
    out = parts["player"].copy()
    for m in MEASURES:
        out[f"{m}_diff"] = parts["player"][m] - parts["league"][m]
    return out, unknown


def fill(measure: str, diff: float) -> str:
    """The step of the theme's diverging scale for a difference from league."""
    _, near, far, _ = MEASURES[measure]
    blue2, blue1, gray, red1, red2 = [f for _, f in theme.PCT_SCALE]
    if abs(diff) < near:
        return gray
    if diff < 0:
        return blue2 if diff <= -far else blue1
    return red2 if diff >= far else red1


def _gap(measure: str, diff: float) -> str:
    """A signed difference; "z" keeps a tiny negative from printing as -0.00."""
    return "–" if pd.isna(diff) else format(diff, MEASURES[measure][3].replace("+", "+z"))


def _place(depth: str, direction: str) -> str:
    """A zone in words: "Deep left", "Behind the line, middle"."""
    return f"Behind the line, {direction}" if depth == "behind" else f"{depth.title()} {direction}"


def _unshaded(z: pd.Series, measure: str) -> bool:
    """A rate needs a sample behind it; a share doesn't, since no throws there is a real 0%."""
    return measure != "share" and z["attempts"] < SHADE_FLOOR


def _zone(z: pd.Series, measure: str, unit: str) -> str:
    few = _unshaded(z, measure)
    figures = [("attempts", f'{z["attempts"]:.0f}', unit if z["attempts"] == 1 else f"{unit}s"),
               ("cmp", "–" if pd.isna(z["cmp"]) else f'{z["cmp"]:.0f}%', "complete"),
               ("epa", "–" if pd.isna(z["epa"]) else f'{z["epa"]:+z.2f}', "EPA each"),
               ("share", "–" if pd.isna(z["share"]) else f'{z["share"]:.1f}%', "share")]
    if not z["attempts"]:
        figures = [figures[0], figures[3]] if measure == "share" else figures[:1]
    lines = ""
    for key, value, words in figures:
        # a phone keeps the sample and the measure being shaded
        cls = "on" if key == measure else "" if key == "attempts" else "more"
        lines += f'<i class="{cls}">{value}</i><span class="{cls}">{words}</span>'
    style = "" if few else f' style="background:{fill(measure, z[f"{measure}_diff"])}"'
    return (f'<div class="gw-zone{" few" if few else ""}" role="group" aria-label="{escape(_place(*z.name))}"{style}>'
            f'<div><b>{_gap(measure, z[f"{measure}_diff"])}</b>'
            f'{"" if pd.isna(z[f"{measure}_diff"]) else "<small>vs league</small>"}</div>'
            f'<div class="figs">{lines}</div></div>')


def field_html(cells: pd.DataFrame, measure: str, unit: str = "throw") -> str:
    parts = [CSS, '<div class="gw-field"><div class="corner"></div>'
             + "".join(f'<div class="dir">{d.title()}</div>' for d in DIRECTIONS)]
    # the yard line under each depth
    lines = {"deep": ("", "20 yards"), "medium": ("", "10 yards"), "short": (" los", "Scrimmage")}
    for depth, name, yards in DEPTHS:
        parts.append(f'<div class="depth"><b>{name}</b> {yards}</div>' + "".join(
            f'<div class="cell {d}">{_zone(cells.loc[(depth, d)], measure, unit)}</div>' for d in DIRECTIONS))
        if depth in lines:
            cls, label = lines[depth]
            parts.append(f'<div class="yard{cls}"><span>{label}</span></div>')
    return "".join(parts) + "</div>"


def scale_html(measure: str, unit: str = "throw") -> str:
    """The five steps, best first, and the unshaded zone."""
    _, near, far, _ = MEASURES[measure]
    near, far, points = (f"{near:.2f}", f"{far:.2f}", "") if measure == "epa" else (f"{near:g}", f"{far:g}", " points")
    names = [f"{far}{points} or more above", f"{near} to {far}{points} above", f"within {near} of the league",
             f"{near} to {far}{points} below", f"{far}{points} or more below"]
    items = "".join(f'<li><i style="background:{f}"></i>{n}</li>' for (_, f), n in zip(reversed(theme.PCT_SCALE), names))
    few = "" if measure == "share" else f'<li><i class="few"></i>under {SHADE_FLOOR} {unit}s, not shaded</li>'
    label = {"epa": f"EPA per {unit}", "cmp": "Completion %", "share": f"Share of {unit}s"}[measure]
    return f'<div><small>{label}, against the league</small><ul>{items}{few}</ul></div>'


def standouts(cells: pd.DataFrame, measure: str, unit: str = "throw") -> list[tuple[str, str, str]]:
    """(heading, zone, sentence) for the furthest zones above and below the league.

    A rate counts only zones over CALL_FLOOR; one such zone, or none, is nothing to compare.
    A share counts every zone, so the least used can be one with no throws at all."""
    share = measure == "share"
    d = cells if share else cells[cells["attempts"] >= CALL_FLOOR]
    gap = f"{measure}_diff"
    if len(d) < 2:
        return []
    hi, lo = d[gap].idxmax(), d[gap].idxmin()
    if share:
        names = ("Used most, against the league", "Used least, against the league")
    else:  # the best of a poor set isn't a strength, nor the worst of a good one a weakness
        names = ("Strongest zone" if d.at[hi, gap] > 0 else "Closest to the league",
                 "Weakest zone" if d.at[lo, gap] < 0 else "Smallest edge")
    more, less = ("more", "less") if share else ("better", "worse")
    out = []
    for heading, i in zip(names, (hi, lo)):
        z = d.loc[i]
        n = f'{z["attempts"]:.0f} {unit}{"" if z["attempts"] == 1 else "s"}'
        value = {"epa": f'{z["epa"]:+z.2f} EPA per {unit}, on {n}', "cmp": f'{z["cmp"]:.0f}% complete, on {n}',
                 "share": f'{z["share"]:.1f}% of {unit}s ({n})'}[measure]
        size = _gap(measure, z[gap])
        points = "" if measure == "epa" else " point" if size[1:] in ("1", "1.0") else " points"
        side = ("Level with the league" if not size.strip("+-0.") else
                f'{size[1:]}{points} {more if z[gap] > 0 else less} than the league')
        out.append((heading, _place(*i), f"{side}: {value}"))
    return out


def reading_html(cells: pd.DataFrame, measure: str, unit: str = "throw") -> str:
    pool = f"picked from all {len(cells)} zones" if measure == "share" else f"picked from zones with at least {CALL_FLOOR} {unit}s"
    found = "".join(f"<div><small>{h}, {pool}</small><b>{zone}</b>{text}</div>" for h, zone, text in standouts(cells, measure, unit))
    if not found:
        top = cells["attempts"].idxmax()
        n = cells.at[top, "attempts"]
        found = (f"<div><small>Most used zone</small><b>{_place(*top)}</b>{n:.0f} {unit}{'' if n == 1 else 's'}. Fewer than two "
                 f"zones have {CALL_FLOOR}, too few to call one strong or weak.</div>")
    return f'<div class="gw-read">{found}{scale_html(measure, unit)}</div>'


def render(zones: pd.DataFrame, role: str, player_id: str, season: int, key: str, slot=st) -> None:
    """The map and, beside it, how to read it. `slot` is where the shading control goes."""
    if season < FIRST_SEASON:
        ui.note(f"{NAMES[role]}: not recorded before {FIRST_SEASON}. The source has no throw depth or "
                f"direction for {season}.")
        return
    if zones.empty:
        ui.note(f"Throw locations for {season} aren't in the data loaded here yet.")
        return
    cells, unknown = compare(zones, role, player_id)
    total = int(cells["attempts"].sum())
    if total == 0:
        ui.note(f"No {'throws' if role == 'passer' else 'targets'} with a recorded zone in {season}.")
        return
    unit = "throw" if role == "passer" else "target"
    measure = slot.segmented_control("Shade the zones by", list(MEASURES), default="epa", required=True, key=key,
                                     format_func={"epa": "EPA", "cmp": "Completion %", "share": f"Share of {unit}s"}.get)
    against = "all throws" if role == "passer" else "all targeted throws, every position"
    big = {"epa": f"[[EPA]] per {unit}", "cmp": "completion %, in points", "share": f"share of {unit}s, in points"}[measure]
    field, reading = st.columns([68, 32])
    with field:
        ui.section(NAMES[role], f"big number = {big}, against the league in that zone",
                   graphic=ui.graphic("player", player=player_id, season=season, t="map", by=None if measure == "epa" else measure))
        st.markdown(field_html(cells, measure, unit), unsafe_allow_html=True)
    with reading:
        ui.section("Reading the map")
        st.markdown(reading_html(cells, measure, unit), unsafe_allow_html=True)
        missing = (f"{unknown} more had no recorded zone and {'is' if unknown == 1 else 'are'} left out."
                   if unknown else f"Every {unit} had a recorded zone.")
        ui.note(("Blue means more often and orange less often, not better or worse. " if measure == "share" else
                 "Blue is better than the league, orange is worse. ")
                + f"**Most zones hold few {unit}s, so treat single zones as description, not skill.** "
                f"League = {against}, same season and zone. "
                f"{total} {unit}{'' if total == 1 else 's'} with a recorded zone, {season} regular season. {missing}")
