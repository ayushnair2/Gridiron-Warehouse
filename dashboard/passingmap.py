"""A player's throws on a field: depth by direction, against the league's in the same zones.

Works on the passing_zones frame (one row per role, player and zone; 'LEAGUE' rows hold
the league totals), so it is tested without a warehouse. Every number is a total over a
total; shading only ever repeats a difference that is printed in the same cell.
"""

from html import escape

import pandas as pd
import streamlit as st

import theme

FIRST_SEASON = 2006
DEPTHS = [("deep", "Deep · 20+ yards"), ("medium", "Medium · 10–19 yards"),
          ("short", "Short · 0–9 yards"), ("behind", "Behind the line")]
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
.gw-field {{ max-width: 760px; background: {theme.SURFACE}; border: 1px solid {theme.BORDER};
  border-radius: 10px; padding: 8px 10px 10px; margin-bottom: 10px; color: {theme.TEXT}; }}
.gw-field-row {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px; }}
.gw-field-head {{ font-size: 12px; color: {theme.TEXT_2}; text-align: center; }}
.gw-field-depth {{ font-size: 12px; color: {theme.TEXT_2}; margin: 5px 0 3px; }}
.gw-field-line {{ height: 7px; margin-top: 6px; border-bottom: 1px solid {theme.AXIS};
  background: repeating-linear-gradient(90deg, {theme.AXIS} 0 1px, transparent 1px 14px); }}
.gw-field-line.los {{ border-bottom: 2px solid {theme.TEXT_2}; }}
.gw-zone {{ border-radius: 6px; padding: 6px 10px; font-size: 13px; line-height: 1.45;
  border: 1px solid transparent; min-width: 0; }}
.gw-zone.few {{ background: {theme.BG}; border: 1px dashed {theme.AXIS}; }}
.gw-zone > div {{ display: grid; grid-template-columns: 1fr auto minmax(44px, auto); gap: 6px;
  white-space: nowrap; }}
.gw-zone span {{ text-align: right; }} .gw-zone span:first-child {{ text-align: left; }}
.gw-zone .on {{ font-weight: 700; }}
@media (max-width: 640px) {{
  .gw-field {{ padding: 6px 6px 8px; }}
  .gw-field-row {{ gap: 4px; }}
  .gw-zone {{ padding: 5px; font-size: 11px; }}
  .gw-zone > div {{ gap: 3px; grid-template-columns: 1fr auto minmax(32px, auto); }}
}}
</style>"""


def compare(zones: pd.DataFrame, role: str, player_id: str) -> tuple[pd.DataFrame, int]:
    """The twelve zones with the player's rates and the gaps to the league, and how many
    of the player's throws had no zone. Shares are of throws with a recorded zone."""
    grid = pd.MultiIndex.from_product([[d for d, _ in DEPTHS], DIRECTIONS], names=["depth", "direction"])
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


def _zone(z: pd.Series, measure: str, where: str) -> str:
    few = z["attempts"] < SHADE_FLOOR

    def line(key, label, value):
        d = z[f"{key}_diff"]
        fmt = MEASURES[key][3]
        # "z" keeps a tiny negative from printing as -0.00
        gap = "" if pd.isna(d) else format(d, fmt.replace("+", "+z"))
        return (f'<div class="{"on" if key == measure else ""}"><span>{label}</span>'
                f'<span>{value}</span><span>{gap}</span></div>')
    rows = f'<div><span>Throws</span><span>{z["attempts"]:.0f}</span><span></span></div>'
    rows += line("share", "Share", "–" if pd.isna(z["share"]) else f'{z["share"]:.1f}%')
    rows += line("cmp", "Cmp", "–" if pd.isna(z["cmp"]) else f'{z["cmp"]:.0f}%')
    rows += line("epa", "EPA", "–" if pd.isna(z["epa"]) else f'{z["epa"]:z.2f}')
    style = "" if few else f' style="background:{fill(measure, z[f"{measure}_diff"])};color:{theme.PCT_TEXT}"'
    return f'<div class="gw-zone{" few" if few else ""}" role="group" aria-label="{escape(where)}"{style}>{rows}</div>'


def field_html(cells: pd.DataFrame, measure: str) -> str:
    parts = [CSS, '<div class="gw-field"><div class="gw-field-row gw-field-head">'
             + "".join(f"<div>{d.title()}</div>" for d in DIRECTIONS) + "</div>"]
    for depth, label in DEPTHS:
        if depth == "behind":
            parts.append('<div class="gw-field-line los"></div><div class="gw-field-depth">'
                         'Behind the line of scrimmage</div>')
        else:
            if depth != "deep":
                parts.append('<div class="gw-field-line"></div>')
            parts.append(f'<div class="gw-field-depth">{label}</div>')
        parts.append('<div class="gw-field-row">' + "".join(
            _zone(cells.loc[(depth, d)], measure, f"{label}, {d}") for d in DIRECTIONS) + "</div>")
    return "".join(parts) + "</div>"


def legend(measure: str) -> str:
    label, near, far, fmt = MEASURES[measure]
    num = (lambda v: f"{v:.2f}") if fmt.endswith("2f") else (lambda v: f"{v:g} pts")
    names = [f"{num(far)}+ below", "below", f"within {num(near)}", "above", f"{num(far)}+ above"]
    items = "".join(f'<span><i style="background:{f}"></i>{n}</span>' for (_, f), n in zip(theme.PCT_SCALE, names))
    return (f'<div class="gw-legend"><span>{label} vs league</span>{items}'
            f'<span>dashed = under {SHADE_FLOOR} throws, not shaded</span></div>')


def render(zones: pd.DataFrame, role: str, player_id: str, season: int, key: str) -> None:
    if season < FIRST_SEASON:
        st.info(f"Passing map: not recorded before {FIRST_SEASON}. The source has no throw depth or "
                f"direction for {season}.")
        return
    if zones.empty:
        st.info(f"Throw locations for {season} aren't in the data loaded here yet.")
        return
    cells, unknown = compare(zones, role, player_id)
    total = int(cells["attempts"].sum())
    if total == 0:
        st.info(f"No {'throws' if role == 'passer' else 'targets'} with a recorded zone in {season}.")
        return
    measure = st.segmented_control("Shade by, compared with the league", list(MEASURES),
                                   default="epa", required=True, key=key,
                                   format_func=lambda m: MEASURES[m][0])
    st.markdown(field_html(cells, measure) + legend(measure), unsafe_allow_html=True)
    what, against = (("throws", "all throws") if role == "passer" else
                     ("throws to this player", "all targeted throws, every position"))
    missing = (f"{unknown} more had no recorded zone and {'is' if unknown == 1 else 'are'} left out."
               if unknown else "Every throw had a recorded zone.")
    st.caption(f"{total} {what} with a recorded zone, {season} regular season. {missing} "
               f"In each zone the last number is the difference from the league average ({against}, same season and zone): "
               "points for share and completion %, EPA per attempt for EPA. "
               + ("Red means more often and blue less often, not better or worse. " if measure == "share" else "")
               + "Most zones hold few throws, so treat single zones as description, not skill.")
