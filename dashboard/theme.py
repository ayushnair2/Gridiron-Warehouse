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
  --bg: {BG}; --surface: {SURFACE}; --border: {BORDER}; --text: {TEXT}; --text-2: {TEXT_2};
  --accent: {ACCENT};
}}
/* tabular numerals everywhere a number can sit above another */
.stApp, .stDataFrame, .gw-tile, .gw-bar, .vega-embed {{ font-variant-numeric: tabular-nums; }}
.block-container {{ padding-top: 3.2rem; padding-bottom: 2rem; max-width: 1280px; }}
[data-testid="stVerticalBlock"] {{ gap: 0.75rem; }}
h1 {{ font-size: {FS['xxl']}px !important; letter-spacing: -0.01em; }}
h2 {{ font-size: {FS['xl']}px !important; }}
h3 {{ font-size: {FS['lg']}px !important; }}
[data-testid="stCaptionContainer"] {{ color: var(--text-2); font-size: {FS['sm']}px; }}

.gw-header {{ display: flex; align-items: center; gap: 16px; padding: 4px 0 8px; }}
.gw-badge {{ flex: none; width: 60px; height: 60px; border-radius: 12px; display: flex;
  align-items: center; justify-content: center; font-weight: 700; font-size: {FS['xl']}px;
  box-sizing: border-box; }}
.gw-name {{ font-size: {FS['xxl']}px; font-weight: 700; line-height: 1.15; color: var(--text);
  overflow-wrap: anywhere; }}
.gw-meta {{ font-size: {FS['base']}px; color: var(--text-2); margin-top: 2px; }}
.gw-meta b {{ color: var(--text); font-weight: 600; }}

.gw-tiles {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(132px, 1fr)); gap: 8px; }}
.gw-tiles.wide {{ grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); }}
.gw-tile {{ background: var(--surface); border: 1px solid var(--border); border-radius: 10px;
  padding: 10px 12px; min-width: 0; }}
.gw-tile-label {{ font-size: {FS['xs']}px; color: var(--text-2); text-transform: uppercase;
  letter-spacing: 0.04em; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.gw-tile-value {{ font-size: {FS['xl']}px; font-weight: 650; color: var(--text); margin-top: 2px;
  white-space: nowrap; }}
.gw-tile-sub {{ font-size: {FS['xs']}px; color: var(--text-2); margin-top: 2px; }}

.gw-bars {{ display: grid; gap: 6px; margin-bottom: 10px; }}
.gw-bar {{ display: grid; grid-template-columns: minmax(96px, 168px) 1fr 64px 44px; align-items: center;
  gap: 10px; font-size: {FS['sm']}px; color: var(--text); }}
.gw-bar-label {{ color: var(--text-2); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.gw-bar-track {{ height: 14px; background: {GRID}; border-radius: 4px; position: relative; }}
.gw-bar-fill {{ height: 100%; border-radius: 4px; }}
.gw-bar-mid {{ position: absolute; left: 50%; top: -2px; bottom: -2px; width: 1px; background: {AXIS}; }}
.gw-bar-value {{ text-align: right; }}
.gw-bar-pct {{ text-align: center; font-weight: 700; border-radius: 4px; padding: 1px 0;
  color: {PCT_TEXT}; }}
.gw-legend {{ display: flex; flex-wrap: wrap; gap: 4px 12px; font-size: {FS['xs']}px; color: var(--text-2); }}
.gw-legend span i {{ display: inline-block; width: 10px; height: 10px; border-radius: 2px;
  margin-right: 4px; vertical-align: -1px; }}
@media (max-width: 640px) {{
  .block-container {{ padding-left: 16px; padding-right: 16px; }}
  .gw-name {{ font-size: {FS['xl']}px; }}
  .gw-badge {{ width: 48px; height: 48px; font-size: {FS['lg']}px; }}
  .gw-bar {{ grid-template-columns: minmax(84px, 1fr) 1.2fr 56px 40px; gap: 6px; }}
  .gw-tiles {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
  .gw-tiles.wide {{ grid-template-columns: 1fr; }}
}}
</style>
"""


@alt.theme.register("gridiron", enable=True)
def chart_theme() -> alt.theme.ThemeConfig:
    axis = {"labelColor": TEXT_2, "titleColor": TEXT_2, "gridColor": GRID, "domainColor": AXIS,
            "tickColor": AXIS, "labelFont": FONT, "titleFont": FONT, "labelFontSize": 12,
            "titleFontSize": 12, "titleFontWeight": 500}
    return {"config": {
        "background": BG,
        "font": FONT,
        "view": {"stroke": None},
        "axis": axis,
        "legend": {"labelColor": TEXT_2, "titleColor": TEXT_2, "labelFont": FONT, "titleFont": FONT},
        "title": {"color": TEXT, "font": FONT, "fontSize": 15, "anchor": "start"},
        "text": {"color": TEXT, "font": FONT, "fontSize": 12},
        "line": {"strokeWidth": 2},
        "bar": {"cornerRadiusEnd": 3},
    }}
