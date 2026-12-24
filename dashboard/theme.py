"""Design tokens, colour rules and the chart theme shared by every page.

Colour has three jobs here and they never mix:
  - ACCENT marks interactive and highlighted elements (one colour for the whole app)
  - team colours identify a team (jersey badge, scatter dots); they never encode a value
  - the percentile scale encodes how a player ranks, always beside the number itself
"""

import altair as alt

BG = "#12151B"
SURFACE = "#1A1E26"
BORDER = "#2A303B"
LINE = "#1F242D"  # row rules inside tables
TEXT = "#E8EAED"
TEXT_2 = "#A3ABB9"
GRID = "#262B35"
AXIS = "#3A4150"
ACCENT = "#3CC8B4"
# Streamlit's own sans, so chart text matches the page
FONT = '"Source Sans", "Source Sans Pro", sans-serif'

# type scale (px): captions, body, labels, tile values, page title
FS = {"xs": 12, "sm": 13, "base": 15, "lg": 18, "xl": 24, "xxl": 30}

# Diverging percentile scale: blue below average, gray around it, red above. Blue and
# red stay distinct under protan, deutan and tritan vision (worst CVD dE 22 between the
# poles), each arm darkens toward the middle in equal steps, and white text clears
# 4.5:1 on every step. Higher percentile always means better: "lower is better"
# metrics are flipped before they reach this scale.
PCT_SCALE = [  # (upper bound, fill)
    (10, "#2D62C0"),
    (30, "#3E5A8C"),
    (70, "#4F5563"),
    (90, "#8E3D3B"),
    (101, "#C2362F"),
]
PCT_TEXT = "#FFFFFF"


def _channel(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def contrast(a: str, b: str) -> float:
    hi, lo = sorted([luminance(a), luminance(b)], reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def text_on(fill: str) -> str:
    """Black or white, whichever reads better on `fill`."""
    return "#FFFFFF" if contrast("#FFFFFF", fill) >= contrast("#111111", fill) else "#111111"


def _mix(hex_color: str, toward: str, t: float) -> str:
    a = [int(hex_color.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
    b = [int(toward.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
    return "#" + "".join(f"{round(x + (y - x) * t):02X}" for x, y in zip(a, b))


def identity_color(color: str, color2: str, against: str = BG) -> str:
    """A team colour that stays visible on the page (3:1, the non-text minimum).

    Primary first, then secondary; if both are too dark (NYJ: green and black), the
    primary is lightened just enough, keeping its hue.
    """
    for c in (color, color2):
        if contrast(c, against) >= 3:
            return c
    t = 0.0
    while contrast(_mix(color, "#FFFFFF", t), against) < 3:
        t += 0.05
    return _mix(color, "#FFFFFF", t)


def pct_fill(pct: float) -> str:
    for bound, fill in PCT_SCALE:
        if pct < bound:
            return fill
    return PCT_SCALE[-1][1]


def ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


CSS = f"""
<style>
:root {{
  --bg: {BG}; --surface: {SURFACE}; --border: {BORDER}; --line: {LINE}; --text: {TEXT};
  --text-2: {TEXT_2}; --accent: {ACCENT};
}}
/* tabular numerals wherever a number can sit above another */
.stApp, .gw-table, .gw-tile, .gw-bar, .vega-embed {{ font-variant-numeric: tabular-nums; }}
.block-container {{ padding-top: 3.4rem; padding-bottom: 3rem; max-width: 1240px; }}
[data-testid="stVerticalBlock"] {{ gap: 0.6rem; }}
h1 {{ font-size: {FS['xxl']}px !important; font-weight: 700 !important; letter-spacing: -0.015em;
  padding: 0 !important; }}
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {{ color: var(--text-2);
  font-size: {FS['xs']}px; line-height: 1.45; max-width: 92ch; }}
/* compact widget labels: the control is the point, not its label */
[data-testid="stWidgetLabel"] p {{ font-size: {FS['xs']}px; color: var(--text-2); }}

/* bottom margins on these blocks include 1rem that Streamlit takes back: its markdown
   container has a -1rem margin, which would pull the next element over this one */
.gw-kicker {{ font-size: {FS['sm']}px; color: var(--text-2); margin: 2px 0 14px; line-height: 1.4; }}
.gw-kicker b {{ color: var(--text); font-weight: 600; }}
.gw-section {{ display: flex; align-items: baseline; gap: 10px; border-bottom: 1px solid var(--border);
  padding-bottom: 6px; margin: 18px 0 18px; }}
.gw-section .t {{ font-size: {FS['base']}px; font-weight: 650; color: var(--text); }}
.gw-section span {{ font-size: {FS['xs']}px; color: var(--text-2); }}

.gw-header {{ display: flex; align-items: center; gap: 16px; padding: 2px 0 4px;
  margin-bottom: 20px; }}
.gw-badge {{ flex: none; width: 56px; height: 56px; border-radius: 12px; display: flex;
  align-items: center; justify-content: center; font-weight: 700; font-size: {FS['xl']}px;
  box-sizing: border-box; }}
.gw-name {{ font-size: {FS['xxl']}px; font-weight: 700; line-height: 1.1; color: var(--text);
  letter-spacing: -0.015em; overflow-wrap: anywhere; }}
.gw-meta {{ font-size: {FS['sm']}px; color: var(--text-2); margin-top: 4px; }}
.gw-meta b {{ color: var(--text); font-weight: 600; }}

.gw-tiles {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 1px;
  background: var(--border); border: 1px solid var(--border); border-radius: 10px; overflow: hidden;
  margin-bottom: 4px; }}
.gw-tile {{ background: var(--bg); padding: 10px 14px 11px; min-width: 0; }}
.gw-tile-label {{ font-size: {FS['xs']}px; color: var(--text-2); white-space: nowrap; overflow: hidden;
  text-overflow: ellipsis; }}
.gw-tile-value {{ font-size: {FS['xl']}px; font-weight: 650; color: var(--text); margin-top: 1px;
  white-space: nowrap; letter-spacing: -0.01em; }}
.gw-tile-sub {{ font-size: {FS['xs']}px; color: var(--text-2); margin-top: 1px; white-space: nowrap;
  overflow: hidden; text-overflow: ellipsis; }}
.gw-tile-sub b {{ color: var(--text); font-weight: 600; }}

.gw-bars {{ display: grid; gap: 7px; margin: 4px 0 8px; }}
.gw-bar {{ display: grid; grid-template-columns: minmax(92px, 150px) 58px 1fr 34px; align-items: center;
  gap: 10px; font-size: {FS['sm']}px; color: var(--text); }}
.gw-bar-label {{ color: var(--text-2); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.gw-bar-value {{ text-align: right; font-weight: 600; }}
.gw-bar-track {{ height: 10px; background: {GRID}; border-radius: 3px; position: relative; }}
.gw-bar-fill {{ height: 100%; border-radius: 3px; }}
.gw-bar-mid {{ position: absolute; left: 50%; top: -3px; bottom: -3px; width: 1px; background: {AXIS}; }}
.gw-bar-pct {{ text-align: right; font-weight: 700; color: var(--text); }}
.gw-legend {{ display: flex; flex-wrap: wrap; gap: 4px 12px; font-size: {FS['xs']}px; color: var(--text-2); }}
.gw-legend i {{ display: inline-block; width: 10px; height: 10px; border-radius: 2px;
  margin-right: 4px; vertical-align: -1px; }}

/* Streamlit pulls the next element up under markdown blocks; keep captions clear */
.gw-table-wrap, .gw-bars {{ margin-bottom: 1rem; }}
.gw-tiles {{ margin-bottom: 0.9rem !important; }}
.gw-legend {{ margin-bottom: 0.8rem; }}
.gw-table-wrap {{ overflow-x: auto; border: 1px solid var(--border); border-radius: 10px; }}
table.gw-table {{ border-collapse: separate; border-spacing: 0; width: 100%; font-size: {FS['sm']}px;
  color: var(--text); margin: 0; }}
.gw-table th {{ position: sticky; top: 0; z-index: 2; background: var(--surface); color: var(--text-2);
  font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em;
  text-align: right; padding: 7px 10px; border-bottom: 1px solid var(--border); white-space: nowrap; }}
.gw-table td {{ text-align: right; padding: 5px 10px; border-bottom: 1px solid var(--line);
  white-space: nowrap; background: var(--bg); }}
.gw-table tr:last-child td {{ border-bottom: none; }}
.gw-table .l {{ text-align: left; }}
.gw-table .rk {{ color: var(--text-2); width: 1%; }}
.gw-table .stick {{ position: sticky; left: 0; z-index: 1; }}
.gw-table th.stick {{ z-index: 3; }}
.gw-table tr.hl td {{ font-weight: 650; }}
.gw-table tr.hl td.stick, .gw-table tr.hl td.rk {{ box-shadow: inset 3px 0 0 var(--accent); }}
.gw-table .p {{ color: var(--text-2); font-size: 11px; margin-left: 6px; display: inline-block;
  min-width: 18px; text-align: right; }}
.gw-table a {{ color: var(--text); text-decoration: none; font-weight: 600; }}
.gw-table a:hover {{ color: var(--accent); text-decoration: underline; }}
.gw-sw {{ display: inline-block; width: 8px; height: 8px; border-radius: 2px; margin-right: 6px;
  vertical-align: 0; }}
.gw-dim {{ color: var(--text-2); }}
.gw-answer {{ font-size: {FS['lg']}px; font-weight: 600; color: var(--text); line-height: 1.4;
  margin: 4px 0 10px; max-width: 70ch; }}
.gw-options {{ margin: 0 0 8px 1.1em; padding: 0; }}
.gw-options li {{ margin: 2px 0; }}
.gw-options a, .gw-legend a, .gw-kicker a, .gw-footer a {{ color: var(--accent); }}
.gw-footer {{ margin-top: 40px; padding-top: 12px; border-top: 1px solid var(--line);
  font-size: {FS['xs']}px; color: var(--text-2); line-height: 1.6; }}
/* the footer is drawn first (see app.py) and shown last */
[data-testid="stElementContainer"]:has(.gw-footer) {{ order: 9999; }}
.gw-footer span + span::before {{ content: " · "; }}

@media (max-width: 640px) {{
  .block-container {{ padding-left: 16px; padding-right: 16px; padding-top: 3.6rem; }}
  .gw-name {{ font-size: {FS['xl']}px; }}
  .gw-badge {{ width: 46px; height: 46px; font-size: {FS['lg']}px; }}
  .gw-bar {{ grid-template-columns: minmax(80px, 1fr) 50px 1fr 28px; gap: 8px; }}
  .gw-tiles {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
  .gw-table {{ font-size: 12px; }}
  .gw-table td, .gw-table th {{ padding-left: 8px; padding-right: 8px; }}
}}
</style>
"""


def tint(fill: str) -> str:
    """A percentile fill blended into the page, for table cells that carry text."""
    return _mix(fill, BG, 0.5)


@alt.theme.register("gridiron", enable=True)
def chart_theme() -> alt.theme.ThemeConfig:
    axis = {"labelColor": TEXT_2, "titleColor": TEXT_2, "gridColor": GRID, "domain": False,
            "ticks": False, "labelFont": FONT, "titleFont": FONT, "labelFontSize": 12,
            "titleFontSize": 12, "titleFontWeight": 500, "labelPadding": 6, "titlePadding": 10}
    return {"config": {
        "background": BG,
        "font": FONT,
        "padding": {"left": 4, "right": 12, "top": 8, "bottom": 4},
        "view": {"stroke": None},
        "axis": axis,
        "axisX": {"grid": False},
        "axisY": {"grid": True},
        "legend": {"labelColor": TEXT_2, "titleColor": TEXT_2, "labelFont": FONT, "titleFont": FONT,
                   "orient": "top", "labelFontSize": 12},
        "title": {"color": TEXT, "font": FONT, "fontSize": 14, "anchor": "start", "fontWeight": 600},
        "text": {"color": TEXT, "font": FONT, "fontSize": 12},
        "line": {"strokeWidth": 2.5},
        "bar": {"cornerRadiusEnd": 3},
    }}
