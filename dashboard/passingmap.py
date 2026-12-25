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
DEPTHS = [("deep", "Deep", "20+ yards"), ("medium", "Medium", "10–19 yards"),
          ("short", "Short", "0–9 yards"), ("behind", "Behind", "the line")]
DIRECTIONS = ["left", "middle", "right"]
SHADE_FLOOR = 10  # throws in a zone; below this one completion moves the rate too far to colour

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
.gw-zone > b {{ font-size: {theme.FS['xxl']}px; line-height: 1.1; letter-spacing: -.02em; white-space: nowrap; }}
.gw-zone > div {{ display: grid; grid-template-columns: auto auto; gap: 0 1ch; font-size: {theme.FS['xs']}px; line-height: 1.5;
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
  .gw-zone > b {{ font-size: {theme.FS['xl']}px; }}
  .gw-zone > div {{ display: block; }} .gw-zone i {{ margin-right: 1ch; }}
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


def _zone(z: pd.Series, measure: str) -> str:
    few = z["attempts"] < SHADE_FLOOR
    figures = [("attempts", f'{z["attempts"]:.0f}', "throw" if z["attempts"] == 1 else "throws"),
               ("cmp", "–" if pd.isna(z["cmp"]) else f'{z["cmp"]:.0f}%', "complete"),
               ("epa", "–" if pd.isna(z["epa"]) else f'{z["epa"]:z.2f}', "EPA each"),
               ("share", "–" if pd.isna(z["share"]) else f'{z["share"]:.1f}%', "of throws")]
    if not z["attempts"]:
        figures = figures[:1]
    lines = ""
    for key, value, words in figures:
        # a phone keeps the sample and the measure being shaded
        cls = "on" if key == measure else "" if key == "attempts" else "more"
        lines += f'<i class="{cls}">{value}</i><span class="{cls}">{words}</span>'
    style = "" if few else f' style="background:{fill(measure, z[f"{measure}_diff"])}"'
    return (f'<div class="gw-zone{" few" if few else ""}" role="group" aria-label="{escape(_place(*z.name))}"{style}>'
            f'<b>{_gap(measure, z[f"{measure}_diff"])}</b><div>{lines}</div></div>')


def field_html(cells: pd.DataFrame, measure: str) -> str:
    parts = [CSS, '<div class="gw-field"><div class="corner"></div>'
             + "".join(f'<div class="dir">{d.title()}</div>' for d in DIRECTIONS)]
    # the yard line under each depth
    lines = {"deep": ("", "20 yards"), "medium": ("", "10 yards"), "short": (" los", "Scrimmage")}
    for depth, name, yards in DEPTHS:
        parts.append(f'<div class="depth"><b>{name}</b> {yards}</div>' + "".join(
            f'<div class="cell {d}">{_zone(cells.loc[(depth, d)], measure)}</div>' for d in DIRECTIONS))
        if depth in lines:
            cls, label = lines[depth]
            parts.append(f'<div class="yard{cls}"><span>{label}</span></div>')
    return "".join(parts) + "</div>"


def scale_html(measure: str) -> str:
    """The five steps, best first, and the unshaded zone."""
    label, near, far, _ = MEASURES[measure]
    near, far, unit = (f"{near:.2f}", f"{far:.2f}", "") if measure == "epa" else (f"{near:g}", f"{far:g}", " points")
    names = [f"{far}{unit} or more above", f"{near} to {far}{unit} above", f"within {near} of the league",
             f"{near} to {far}{unit} below", f"{far}{unit} or more below"]
    items = "".join(f'<li><i style="background:{f}"></i>{n}</li>' for (_, f), n in zip(reversed(theme.PCT_SCALE), names))
    return (f'<div><small>{label}, against the league</small><ul>{items}'
            f'<li><i class="few"></i>under {SHADE_FLOOR} throws, not shaded</li></ul></div>')


def standouts(cells: pd.DataFrame, measure: str) -> list[tuple[str, str, str]]:
    """(heading, zone, sentence) for the furthest zones above and below the league, among
    zones over the sample floor. One such zone, or none, is nothing to compare."""
    d = cells[cells["attempts"] >= SHADE_FLOOR]
    gap = f"{measure}_diff"
    if len(d) < 2:
        return []
    share = measure == "share"
    out = []
    for heading, i in [("Used most, against the league" if share else "Strongest zone", d[gap].idxmax()),
                       ("Used least, against the league" if share else "Weakest zone", d[gap].idxmin())]:
        z = d.loc[i]
        value = {"epa": f'{z["epa"]:z.2f} EPA per attempt', "cmp": f'{z["cmp"]:.0f}% complete',
                 "share": f'{z["share"]:.1f}% of throws'}[measure]
        size = _gap(measure, z[gap])
        side = ("level with the league" if not size.strip("+-0.") else
                f'{size[1:]}{"" if measure == "epa" else " points"} {"above" if z[gap] > 0 else "below"} the league')
        out.append((heading, _place(*i), f'{value}, {side}, on {z["attempts"]:.0f} throws'))
    return out


def reading_html(cells: pd.DataFrame, measure: str) -> str:
    found = "".join(f"<div><small>{h}</small><b>{zone}</b>{text}</div>" for h, zone, text in standouts(cells, measure))
    if not found:
        found = f"<div>Fewer than two zones have {SHADE_FLOOR} throws, too few to call one strong or weak.</div>"
    return f'<div class="gw-read">{found}{scale_html(measure)}</div>'


def render(zones: pd.DataFrame, role: str, player_id: str, season: int, key: str, slot=st) -> None:
    """The map and, beside it, how to read it. `slot` is where the shading control goes."""
    if season < FIRST_SEASON:
        ui.note(f"Passing map: not recorded before {FIRST_SEASON}. The source has no throw depth or "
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
    measure = slot.segmented_control("Shade the zones by", list(MEASURES), default="epa", required=True, key=key,
                                     format_func=lambda m: "EPA" if m == "epa" else MEASURES[m][0])
    what, against = (("throw" if total == 1 else "throws", "all throws") if role == "passer" else
                     (f"throw{'' if total == 1 else 's'} to this player", "all targeted throws, every position"))
    big = {"epa": "[[EPA]] per attempt", "cmp": "completion %, in points", "share": "share of throws, in points"}[measure]
    field, reading = st.columns([68, 32])
    with field:
        ui.section("Passing map", f"big number = {big}, against the league in that zone")
        st.markdown(field_html(cells, measure), unsafe_allow_html=True)
    with reading:
        ui.section("Reading the map")
        st.markdown(reading_html(cells, measure), unsafe_allow_html=True)
        missing = (f"{unknown} more had no recorded zone and {'is' if unknown == 1 else 'are'} left out."
                   if unknown else "Every throw had a recorded zone.")
        ui.note(("Blue means more often and orange less often, not better or worse. " if measure == "share" else
                 "Blue is better than the league, orange is worse. ")
                + "**Most zones hold few throws, so treat single zones as description, not skill.** "
                f"League = {against}, same season and zone. "
                f"{total} {what} with a recorded zone, {season} regular season. {missing}")
