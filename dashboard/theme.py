"""Design tokens, colour rules and the chart theme shared by every page: a dense terminal.

Colour is only ever a sign, so it always means the same thing:
  - POS (blue) is above zero, above average or above the median; NEG (orange) is below
  - selection and hover are reverse video (dark on light), never a colour
  - team colours identify a team in a small swatch; they never encode a value
Every coloured mark has its number printed beside it.
"""

import altair as alt
from altair.utils import schemapi

BG = "#000000"
SURFACE = "#1F1F1F"  # pane headers
BORDER = "#3A3A3A"
LINE = "#242424"  # row rules and hover
TEXT = "#E8E8E8"
TEXT_2 = "#A3A3A3"
FIELD = "#7A7A7A"  # everyone else: ticks and lines that give context
GRID = "#2B2B2B"
AXIS = "#6E6E6E"
POS = "#6FB7FF"
NEG = "#FF9457"
ACCENT = TEXT  # highlighted marks are the brightest ink, not a hue
FONT = "'Iosevka Charon Mono', ui-monospace, Menlo, Consolas, monospace"

# type scale (px). nothing on a page is smaller than xs, phones included
FS = {"xs": 13, "sm": 14, "base": 14, "lg": 18, "xl": 22, "xxl": 30, "hero": 44}

# Diverging percentile scale: orange below average, gray around it, blue above. The poles
# stay distinct under protan, deutan and tritan vision (OKLab distance 26 or more), and white
# text clears 4.5:1 on every step. Higher percentile always means better: "lower is better"
# metrics are flipped before they reach this scale.
PCT_SCALE = [  # (upper bound, fill)
    (10, "#C2570F"),
    (30, "#743C14"),
    (70, "#333333"),
    (90, "#234B75"),
    (101, "#1F72C4"),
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
:root {{ --bg: {BG}; --surface: {SURFACE}; --border: {BORDER}; --line: {LINE}; --text: {TEXT}; --text-2: {TEXT_2};
  --pad: 16px; }}

/* --- page shell: panes run edge to edge, ruled, with no gutters --- */
.stApp, .stApp * {{ font-variant-ligatures: none; }}
.stApp {{ font-family: {FONT}; font-size: {FS['base']}px; font-variant-numeric: tabular-nums; }}
header[data-testid="stHeader"] {{ display: none; }}
.block-container {{ max-width: 1680px; padding: 0 0 56px; }}
[data-testid="stVerticalBlock"] {{ gap: 0; }}
[data-testid="stMarkdownContainer"] {{ margin: 0 !important; font-size: {FS['base']}px; line-height: 1.55; }}
[data-testid="stElementContainer"] {{ padding-inline: var(--pad); box-sizing: border-box; }}
[data-testid="stElementContainer"]:has(.gw-bleed) {{ padding-inline: 0; }}
[data-testid="stColumn"] {{ border-left: 1px solid var(--border); }}
[data-testid="stColumn"]:first-child {{ border-left: 0; }}
[data-testid="stHorizontalBlock"] {{ gap: 0; }}
/* a link is a thin solid underline everywhere; a dotted one is a definition */
[data-testid="stMarkdownContainer"] a {{ color: var(--text) !important; text-decoration: underline solid {FIELD} 1px;
  text-underline-offset: 3px; }}
[data-testid="stMarkdownContainer"] a:hover, [data-testid="stMarkdownContainer"] a:focus-visible {{ background: var(--text);
  color: var(--bg) !important; outline: none; }}
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {{ color: var(--text-2); font-size: {FS['xs']}px;
  line-height: 1.55; max-width: 110ch; }}
[data-testid="stCaptionContainer"] {{ padding: 6px 0 14px; opacity: 1 !important; }}
[data-testid="stElementContainer"]:has([data-testid="stButtonGroup"]) {{ padding-block: 10px 8px; }}
[data-testid="stElementContainer"]:has([data-testid="stVegaLiteChart"]) {{ padding: 10px var(--pad) 8px; }}
[data-testid="stElementToolbar"] {{ display: none; }}  /* on hover it covered the caption above the chart */

/* --- top bar --- */
.st-key-bar {{ background: var(--text); padding: 0 var(--pad); align-items: center; min-height: 36px; }}
.st-key-bar [data-testid="stElementContainer"] {{ padding: 0; }}
.st-key-bar .brand {{ font-weight: 700; color: var(--bg); white-space: nowrap; padding-right: 14px; letter-spacing: .02em; }}
.st-key-bar, .st-key-links {{ flex-wrap: nowrap !important; }}
.st-key-links {{ flex: 1 1 auto !important; min-width: 0; align-items: stretch !important; }}
.st-key-links > [data-testid="stElementContainer"] {{ margin: 0 !important; }}
.st-key-links > div, .st-key-links [data-testid="stPageLink"] {{ width: auto !important; flex: none !important; }}
.st-key-bar .here {{ background: var(--bg); color: var(--text); font-weight: 700; font-size: {FS['sm']}px; line-height: 20px; padding: 9px 11px;
  white-space: nowrap; }}
.st-key-bar .state {{ color: #2E2E2E; white-space: nowrap; font-size: {FS['xs']}px; }}
.st-key-bar [data-testid="stPageLink"] a {{ padding: 9px 11px; margin: 0; min-height: 0; border-radius: 0; background: transparent; }}
.st-key-bar [data-testid="stPageLink"] a p {{ color: var(--bg) !important; font-size: {FS['sm']}px; line-height: 20px; }}
.st-key-bar [data-testid="stPageLink"] a:hover, .st-key-bar [data-testid="stPageLink"] a:focus-visible {{ background: #C2C2C2; }}
.st-key-menu {{ display: none; margin-left: auto; }}
.st-key-menu button {{ background: var(--bg) !important; color: var(--text) !important; border-radius: 0; min-height: 44px; white-space: nowrap; }}
.st-key-menu button * {{ color: var(--text) !important; white-space: nowrap; }}
/* the current group's pages, on the page's own background */
.st-key-sub {{ border-bottom: 1px solid var(--border); padding: 0 var(--pad); background: #0B0B0B; }}
.st-key-sub [data-testid="stElementContainer"] {{ padding: 0; margin: 0 !important; width: auto !important; flex: none !important; }}
.st-key-sub [data-testid="stPageLink"] a {{ padding: 7px 11px; margin: 0; min-height: 0; border-radius: 0; background: transparent; }}
.st-key-sub [data-testid="stPageLink"] a p {{ color: var(--text-2) !important; font-size: {FS['sm']}px; line-height: 20px; }}
.st-key-sub [data-testid="stPageLink"] a:hover p, .st-key-sub [data-testid="stPageLink"] a:focus-visible p {{ color: var(--text) !important; }}
.st-key-sub [data-testid="stPageLink"] a:focus-visible {{ outline: 2px solid var(--text); outline-offset: -2px; }}
.st-key-sub .here {{ color: var(--text); font-weight: 700; font-size: {FS['sm']}px; line-height: 20px; padding: 7px 11px 5px;
  border-bottom: 2px solid var(--text); }}
[data-testid="stPopoverBody"] {{ border-radius: 0; width: min(360px, 96vw); padding: 6px; }}
[data-testid="stPopoverBody"] [class*="st-key-group"] {{ flex-wrap: wrap !important; }}
[data-testid="stPopoverBody"] [class*="st-key-group"] > [data-testid="stElementContainer"] {{ width: 50% !important; flex: 0 0 50% !important; }}
[data-testid="stPopoverBody"] [data-testid="stElementContainer"] {{ padding-inline: 4px; }}
[data-testid="stPopoverBody"] [data-testid="stCaptionContainer"] {{ padding: 8px 6px 0; margin-top: 4px; border-top: 1px solid var(--border); }}
[data-testid="stPopoverBody"] [data-testid="stPageLink"] a {{ min-height: 40px; padding: 8px 10px; border-radius: 0; width: 100%; }}
[data-testid="stPopoverBody"] .here {{ background: var(--text); color: var(--bg); font-weight: 700; padding: 9px 10px; }}

/* --- page title: what this page is, in one plain sentence --- */
[data-testid="stElementContainer"]:has(h1) {{ padding-top: 18px; }}
h1 {{ font-size: {FS['xxl']}px !important; font-weight: 700 !important; line-height: 1.15 !important; padding: 0 !important;
  letter-spacing: -.01em; }}
.gw-kicker {{ font-size: {FS['sm']}px; color: var(--text-2); margin: 4px 0 14px; line-height: 1.5; }}
.gw-kicker b {{ color: var(--text); font-weight: 700; }}
.gw-lead {{ font-size: 15px; color: var(--text); max-width: 84ch; margin: 6px 0 2px; line-height: 1.55; }}

/* --- controls: a command line above the data --- */
[class*="st-key-cmd"] {{ border-top: 1px solid var(--border); border-bottom: 1px solid var(--border); background: #0B0B0B; }}
[class*="st-key-cmd"] [data-testid="stColumn"] > div, [class*="st-key-cmd"] > [data-testid="stElementContainer"] {{ padding-block: 8px 10px; }}
[data-testid="stWidgetLabel"] {{ min-height: 0; margin-bottom: 3px; }}
[data-testid="stWidgetLabel"] p {{ font-size: {FS['xs']}px; color: var(--text-2); text-transform: uppercase; letter-spacing: .03em; }}
[data-testid="stTextInputRootElement"] {{ border-radius: 0 !important; }}
/* a column of a control row that holds nothing draws no box */
[class*="st-key-cmd"] [data-testid="stColumn"]:not(:has([data-testid="stElementContainer"])) {{ border-left: 0; }}
[data-tag] {{ border-radius: 0 !important; }}
[data-tag], [data-tag] * {{ color: var(--bg) !important; }}
.stApp input::placeholder {{ color: var(--text-2) !important; opacity: 1; }}
[data-testid="stButtonGroup"] button {{ border-radius: 0 !important; font-size: {FS['sm']}px; min-height: 36px; }}
[data-testid="stButtonGroup"] button p {{ font-size: {FS['sm']}px; }}
[data-testid="stButtonGroup"] button[kind$="Active"], [data-testid="stButtonGroup"] button[aria-checked="true"] {{ background: var(--text) !important;
  border-color: var(--text) !important; }}
[data-testid="stButtonGroup"] button[kind$="Active"] *, [data-testid="stButtonGroup"] button[aria-checked="true"] * {{ color: var(--bg) !important; font-weight: 700; }}
[class*="st-key-cmd"] [data-testid="stColumn"] [data-testid="stElementContainer"]:has([data-testid="stButtonGroup"]) {{ padding-block: 0; }}
[data-testid="InputInstructions"] {{ display: none; }}
[data-testid="stAlert"] {{ padding: 10px 0; }}
[data-testid="stAlertContainer"] {{ background: #141414 !important; color: var(--text) !important; border-left: 3px solid var(--text);
  border-radius: 0; padding: 10px 14px; }}
[data-testid="stAlertContainer"] * {{ color: var(--text) !important; }}
[data-testid="stExpander"] details {{ border-radius: 0; margin: 4px 0 14px; }}

/* --- panes --- */
.gw-section {{ display: flex; justify-content: space-between; align-items: baseline; gap: 14px; background: var(--surface);
  border-top: 1px solid var(--border); padding: 5px var(--pad); }}
.gw-section .t {{ font-size: {FS['sm']}px; font-weight: 700; color: var(--text); text-transform: uppercase; letter-spacing: .03em;
  white-space: nowrap; }}
/* the way into the Studio, on every pane that can be drawn */
[data-testid="stMarkdownContainer"] a.gw-make {{ display: inline-block; font-size: {FS['xs']}px; font-weight: 400; text-transform: none; letter-spacing: 0;
  color: var(--text) !important; text-decoration: none; border: 1px solid {FIELD}; padding: 1px 8px; margin-left: 12px; white-space: nowrap; }}
.gw-make-row a.gw-make {{ margin: 6px 0 10px; padding: 6px 12px; }}
.gw-shot img {{ display: block; width: 100%; height: auto; margin-top: 12px; border: 1px solid var(--border); }}
/* the one filled button: the page's main action */
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primary"] * {{ color: var(--bg) !important; font-weight: 700; }}
.st-key-gs_preview img {{ border: 1px solid var(--border); }}
/* the same button beside a popover, which has no padding of its own */
.st-key-share {{ padding: 0 var(--pad) 10px; gap: 10px !important; }}
.st-key-share [data-testid="stElementContainer"] {{ padding: 0; }}
.st-key-share .gw-make-row a.gw-make {{ margin: 0; }}
.gw-section span.n {{ font-size: {FS['xs']}px; color: #B8B8B8; text-align: right; }}
.gw-note {{ color: var(--text-2); font-size: {FS['xs']}px; padding: 2px 0 14px; max-width: 110ch; line-height: 1.55; }}
.gw-note b {{ color: var(--text); }}

#vg-tooltip-element {{ font-family: {FONT} !important; font-size: {FS['xs']}px !important; background: {SURFACE} !important; color: var(--text) !important;
  border: 1px solid var(--text) !important; border-radius: 0 !important; box-shadow: none !important; opacity: 1 !important; }}
#vg-tooltip-element table tr td.key {{ color: var(--text-2) !important; }}

/* --- definitions: a status line at the foot of the screen, like a terminal's --- */
.gw-def {{ border-bottom: 1px dotted var(--text-2); cursor: help; outline: none; }}
.gw-def:hover, .gw-def:focus {{ background: var(--text); color: var(--bg) !important; }}
.gw-tip {{ display: none; position: fixed; left: 0; right: 0; bottom: 0; z-index: 1000; background: var(--text); color: var(--bg);
  font-size: 15px; font-weight: 400; line-height: 1.5; padding: 10px var(--pad) 12px; text-align: left; white-space: normal;
  text-transform: none; letter-spacing: 0; box-shadow: 0 -1px 0 var(--bg), 0 -2px 0 var(--text); }}
.gw-def:hover > .gw-tip, .gw-def:focus > .gw-tip {{ display: block; }}
.gw-section:has(.gw-def:hover), .gw-section:has(.gw-def:focus) {{ position: relative; z-index: 60; }}

/* --- focal figures --- */
.gw-header {{ display: grid; grid-template-columns: auto 1fr; gap: 4px 20px; align-items: center; padding: 18px var(--pad) 16px; }}
.gw-badge {{ width: 84px; height: 84px; display: flex; align-items: center; justify-content: center; font-weight: 700;
  font-size: {FS['hero']}px; box-sizing: border-box; }}
.gw-name {{ font-size: {FS['hero']}px; font-weight: 700; line-height: 1.05; color: var(--text); letter-spacing: -.02em;
  overflow-wrap: anywhere; }}
.gw-meta {{ font-size: 15px; color: var(--text-2); margin-top: 6px; }}
.gw-meta b {{ color: var(--text); font-weight: 700; }}
.gw-hero {{ display: grid; grid-template-columns: minmax(0, 1.5fr) repeat(auto-fit, minmax(170px, 1fr)); border-top: 1px solid var(--border); }}
.gw-hero > div {{ padding: 14px var(--pad) 16px; border-left: 1px solid var(--border); min-width: 0; }}
.gw-hero > div:first-child {{ border-left: 0; }}
.gw-hero small {{ display: block; font-size: {FS['xs']}px; color: var(--text-2); }}
.gw-hero strong {{ display: block; font-size: {FS['xl']}px; line-height: 1.25; font-weight: 700; white-space: nowrap; }}
.gw-hero strong.words {{ white-space: normal; overflow-wrap: break-word; }}
.gw-hero > div:first-child strong {{ font-size: {FS['hero']}px; line-height: 1.1; letter-spacing: -.02em; }}
.gw-hero em {{ font-style: normal; font-size: {FS['xs']}px; color: var(--text-2); }}
.gw-hero em b {{ color: var(--text); }}
.gw-hero > div:first-child em {{ font-size: {FS['lg']}px; }}

.gw-tiles {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); border-top: 1px solid var(--border);
  overflow: hidden; }}
.gw-tile {{ padding: 9px var(--pad) 11px; min-width: 0; border-left: 1px solid var(--border); margin-left: -1px; }}
.gw-tile-label {{ font-size: {FS['xs']}px; color: var(--text-2); }}
.gw-tile-value {{ font-size: {FS['xl']}px; font-weight: 700; line-height: 1.3; white-space: nowrap; }}
.gw-tile-sub {{ font-size: {FS['xs']}px; color: var(--text-2); }}
.gw-tile-sub b {{ color: var(--text); font-weight: 700; }}

/* the race: one row per candidate, the leader twice the size */
.gw-race {{ padding: 14px var(--pad) 16px; display: grid; gap: 7px; }}
.gw-race > div {{ display: grid; grid-template-columns: minmax(300px, 24%) 110px 1fr; gap: 16px; align-items: center; }}
.gw-race .who {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.gw-race .who i {{ font-style: normal; color: var(--text-2); }}
.gw-race .p {{ text-align: right; font-weight: 700; }}
.gw-race .b {{ height: 12px; background: #171717; }}
.gw-race .b i {{ display: block; height: 100%; min-width: 2px; background: #9A9A9A; }}
.gw-race > div.first .who {{ font-size: {FS['xxl']}px; font-weight: 700; letter-spacing: -.01em; }}
.gw-race > div.first .who i {{ font-size: {FS['sm']}px; font-weight: 400; }}
.gw-race > div.first {{ padding-bottom: 6px; }}
.gw-race > div.first .p {{ font-size: {FS['xxl']}px; }}
.gw-race > div.first .b {{ height: 36px; }}
.gw-race > div.first .b i {{ background: var(--text); }}

/* ranges: what is banked, the 80% range, and the projected finish on one scale */
.gw-ranges {{ padding: 8px var(--pad) 12px; }}
.gw-ranges > div {{ display: grid; grid-template-columns: 22ch minmax(0, 1fr) 8ch 10ch 16ch; gap: 0 14px; align-items: center;
  min-height: 34px; }}
.gw-ranges > .hd {{ min-height: 24px; color: var(--text-2); }}
.gw-ranges .hd > * {{ font-size: {FS['xs']}px; }}
.gw-ranges .who {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.gw-ranges .who em, .gw-ranges .v, .gw-ranges .r {{ font-style: normal; color: var(--text-2); }}
.gw-ranges .v, .gw-ranges .f, .gw-ranges .r {{ text-align: right; white-space: nowrap; }}
.gw-ranges .f {{ font-size: {FS['lg']}px; font-weight: 700; }}
.gw-ranges .hd .f {{ font-size: {FS['xs']}px; font-weight: 400; }}
.gw-ranges small {{ display: none; }}
.gw-ranges .trk {{ position: relative; display: block; height: 34px; }}
.gw-ranges .hd .trk {{ height: 20px; }}
.gw-ranges .trk > * {{ position: absolute; box-sizing: border-box; }}
.gw-ranges .g {{ top: 0; bottom: 0; width: 1px; background: var(--line); }}
.gw-ranges .g.zero {{ background: {AXIS}; }}
.gw-ranges .sofar {{ top: 13px; height: 8px; background: {FIELD}; }}
.gw-ranges .box {{ top: 8px; height: 18px; border: 1px solid var(--text); background: rgba(255,255,255,.14); }}
.gw-ranges .fin {{ top: 4px; height: 26px; width: 4px; margin-left: -2px; background: var(--text); }}
.gw-ranges .t {{ transform: translateX(-50%); white-space: nowrap; }}
.gw-ranges .t:first-child {{ transform: none; }}

/* peers: one tick per qualified player, a block for this one */
.gw-peers {{ padding: 10px var(--pad) 6px; display: grid; gap: 9px; }}
.gw-bar {{ display: grid; grid-template-columns: 17ch 8ch 1fr 4ch; align-items: center; gap: 14px; }}
.gw-bar-label {{ color: var(--text-2); white-space: nowrap; }}
.gw-bar-value {{ text-align: right; font-weight: 700; }}
.gw-bar-pct {{ text-align: right; font-weight: 700; }}
.gw-trk {{ position: relative; display: block; height: 18px; }}
.gw-trk::before {{ content: ""; position: absolute; left: 0; right: 0; top: 8.5px; height: 1px; background: #4A4A4A; }}
.gw-trk i {{ position: absolute; }}
.gw-trk .tk {{ top: 4px; width: 1px; height: 10px; background: #8C8C8C; }}
.gw-trk .me {{ top: 0; width: 7px; height: 18px; margin-left: -3px; outline: 2px solid var(--bg); }}
.pos {{ color: {POS} !important; }} .neg {{ color: {NEG} !important; }}

/* --- tables --- */
.gw-table-wrap {{ padding: 6px var(--pad) 12px; }}
/* a table wider than its pane shows a scrollbar, and a light edge on the side that has more */
.gw-scroll {{ overflow-x: auto; scrollbar-width: auto; scrollbar-color: auto; background:
  linear-gradient(90deg, var(--bg) 30%, transparent) left / 44px 100% no-repeat local,
  linear-gradient(270deg, var(--bg) 30%, transparent) right / 44px 100% no-repeat local,
  linear-gradient(90deg, #6A6A6A, transparent) left / 16px 100% no-repeat scroll,
  linear-gradient(270deg, #6A6A6A, transparent) right / 16px 100% no-repeat scroll; }}
.gw-scroll::-webkit-scrollbar {{ height: 8px; background: var(--line); }}
.gw-scroll::-webkit-scrollbar-thumb {{ background: {FIELD}; }}
table.gw-table {{ border-collapse: collapse; width: 100%; margin: 0; border: 0; font-size: {FS['sm']}px; line-height: 24px; }}
.gw-table th, .gw-table td {{ border: 0 !important; padding: 0 0 0 2ch !important; text-align: right; white-space: nowrap; color: var(--text);
  vertical-align: middle; }}
.gw-table th {{ color: var(--text-2); font-weight: 400; font-size: {FS['xs']}px; vertical-align: bottom; }}
.gw-table th:first-child, .gw-table td:first-child {{ padding-left: 0 !important; }}
.gw-table tbody tr {{ border-top: 1px solid #161616; }}
.gw-table .l {{ text-align: left; }}
.gw-table .rk, .gw-table .dim {{ color: var(--text-2); }}
.gw-table .rk {{ width: 1%; }}
.gw-table .mid {{ text-align: center; }}
.gw-table .stick {{ position: sticky; left: 0; background: var(--bg); z-index: 1; }}
.gw-table th.stick {{ z-index: 2; }}
/* a cell whose definition is open rises above the sticky cells around it */
.gw-table :is(th, td):has(.gw-def:hover, .gw-def:focus) {{ z-index: 60; }}
.gw-table :is(th, td):not(.stick):has(.gw-def:hover, .gw-def:focus) {{ position: relative; }}
.gw-table tbody tr:hover td {{ background: var(--line); }}
.gw-table tr.hl td {{ background: var(--text) !important; color: var(--bg); font-weight: 700; }}
.gw-table tr.hl td a, .gw-table tr.hl .pos, .gw-table tr.hl .neg {{ color: var(--bg) !important; }}
/* a reversed row's text keeps clear of the block's ends, in step with the rows around it */
.gw-table:has(tr.hl) :is(th, td):first-child {{ padding-left: 8px !important; }}
.gw-table:has(tr.hl) :is(th, td):last-child {{ padding-right: 8px !important; }}
.gw-table .tinted {{ padding-right: .8ch !important; }}
.gw-table .p {{ font-size: {FS['xs']}px; margin-left: 1ch; display: inline-block; min-width: 2ch; text-align: right; font-weight: 700; }}
.gw-table .bar {{ width: 22%; min-width: 90px; }}
.gw-div {{ position: relative; display: block; height: 10px; }}
.gw-div i {{ position: absolute; top: 0; bottom: 0; }}
.gw-div::after {{ content: ""; position: absolute; left: var(--z, 0%); top: -5px; bottom: -5px; width: 1px; background: {AXIS}; }}
.gw-more, .gw-slide {{ display: none; }}
.gw-sw {{ display: inline-block; width: 9px; height: 9px; margin-right: 1ch; }}
.gw-dim {{ color: var(--text-2); }}

.gw-pair {{ display: grid; grid-template-columns: 1fr 1fr; gap: 0 2ch; }}
.gw-steps {{ list-style: none; margin: 0 !important; padding: 0 !important; display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  overflow: hidden; }}
.gw-steps li {{ margin: 0 0 0 -1px !important; padding: 9px var(--pad) 13px !important; border-left: 1px solid var(--border); font-size: {FS['xs']}px;
  line-height: 1.55; color: var(--text-2); }}
.gw-steps b {{ display: block; font-size: {FS['sm']}px; color: var(--text); }}
.gw-legend {{ display: flex; flex-wrap: wrap; gap: 4px 16px; font-size: {FS['xs']}px; color: var(--text-2); padding: 6px 0 10px; }}
.gw-legend i {{ display: inline-block; width: 10px; height: 10px; margin-right: 6px; }}
.gw-legend i.pct {{ width: 16px; height: 14px; box-sizing: border-box; border: 1px solid {AXIS}; vertical-align: -2px; }}
.gw-answer {{ font-size: {FS['xxl']}px; font-weight: 700; line-height: 1.35; letter-spacing: -.01em; margin: 0 0 16px; max-width: 70ch; }}
.gw-options {{ margin: 0 0 12px; padding: 0; list-style: none; }}
.gw-options li {{ margin: 0; padding: 0 0 0 2ch; position: relative; }}
.gw-options a {{ display: inline-block; padding: 4px 0; }}
.st-key-search_q input {{ font-size: {FS['lg']}px !important; font-weight: 700; }}
.gw-options li::before {{ content: ">"; color: var(--text-2); position: absolute; left: 0; top: 4px; }}  /* out of the way of a link that wraps */

.gw-foot {{ border-top: 1px solid var(--border); margin-top: 24px; padding: 12px var(--pad); font-size: {FS['xs']}px; color: var(--text-2);
  line-height: 1.8; }}
.gw-foot span + span::before {{ content: "  |  "; color: {AXIS}; white-space: pre; }}
/* the footer is drawn first (see app.py) and shown last */
[data-testid="stElementContainer"]:has(.gw-foot) {{ order: 9999; }}

@media (max-width: 1240px) {{
  .st-key-bar .state {{ display: none; }}
  .gw-pair {{ grid-template-columns: 1fr; line-height: 20px; padding: 3px 0; }}
}}
/* the headline figure takes a row of its own, the rest pair up under it */
@media (max-width: 900px) {{
  .gw-hero {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
  .gw-hero > div {{ border-top: 1px solid var(--line); }}
  .gw-hero > div:first-child {{ grid-column: 1 / -1; border-top: 0; }}
  .gw-hero > div:nth-child(even) {{ border-left: 0; }}
}}
/* a tap outside the open menu closes it and does nothing else */
.stApp:has(.st-key-menu button[aria-expanded="true"])::after {{ content: ""; position: fixed; inset: 0; z-index: 900; }}
/* side-by-side panes take the full width each; a pair inside a pane stays a pair */
@media (min-width: 641px) and (max-width: 1100px) {{
  [data-testid="stColumn"]:not([class*="st-key-cmd"] *):not([data-testid="stColumn"] *) {{ flex: 1 1 100% !important; width: 100% !important;
    min-width: 100% !important; border-left: 0; }}
  /* six figures make two even rows, not five and one */
  .gw-tiles:has(> :nth-child(6):last-child) {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
  .gw-tiles:has(> :nth-child(6):last-child) > :nth-child(-n+3) {{ border-bottom: 1px solid var(--line); }}
  /* five or more inputs in one row take two rows, three to a row */
  [class*="st-key-cmd"] [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"]:nth-child(5)) > [data-testid="stColumn"] {{
    flex: 1 1 33.3% !important; width: 33.3% !important; min-width: 33.3% !important; }}
  [class*="st-key-cmd"] [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"]:nth-child(5)) > [data-testid="stColumn"]:nth-child(3n+1) {{
    border-left: 0; }}
}}
@media (max-width: 860px) {{
  [data-testid="stLayoutWrapper"]:has(> .st-key-links), [data-testid="stLayoutWrapper"]:has(> .st-key-sub), [data-testid="stElementContainer"]:has(.state) {{ display: none !important; }}
  .st-key-menu {{ display: flex; align-items: flex-end; }}
  .st-key-bar {{ padding-right: 0; }}
}}
@media (max-width: 640px) {{
  /* room for a thumb: buttons in pane headers, and the names that open a row */
  [data-testid="stMarkdownContainer"] .gw-section a.gw-make {{ padding: 7px 12px; margin-left: 0; }}
  .gw-table td.stick a {{ display: inline-block; padding: 7px 0; margin: -7px 0; }}
  .gw-section span.n a, .gw-note a {{ padding-block: 6px; }}
  :root {{ --pad: 14px; }}
  [data-testid="stColumn"] {{ border-left: 0; flex: 1 1 100% !important; width: 100% !important; min-width: 100% !important; }}
  /* three or more inputs pair up instead of pushing the data off the screen */
  [class*="st-key-cmd"] [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"]:nth-child(3)) {{ flex-wrap: wrap; }}
  [class*="st-key-cmd"] [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"]:nth-child(3)) > [data-testid="stColumn"] {{
    flex: 1 1 50% !important; width: 50% !important; min-width: 50% !important; }}
  [class*="st-key-cmd"] [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"]:nth-child(3)) > [data-testid="stColumn"]:has([data-testid="stButtonGroup"]) {{
    flex-basis: 100% !important; width: 100% !important; }}
  .gw-answer {{ font-size: {FS['xl']}px; }}
  .gw-options a {{ padding: 9px 0; }}
  .gw-options li::before {{ top: 9px; }}
  /* the chart tooltip is wider than the room beside the pointer: pin it on screen */
  #vg-tooltip-element {{ left: 16px !important; right: auto !important; max-width: calc(100vw - 32px) !important; }}
  .gw-section {{ flex-wrap: wrap; gap: 0 14px; }}
  .gw-section span.n {{ text-align: left; }}
  .gw-section .t {{ display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 12px; white-space: normal; }}
  h1 {{ font-size: 26px !important; }}
  .gw-header {{ gap: 4px 14px; padding-block: 14px; }}
  .gw-badge {{ width: 58px; height: 58px; font-size: {FS['xxl']}px; }}
  .gw-name {{ font-size: {FS['xxl']}px; }}
  .gw-tiles {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
  .gw-tile {{ border-bottom: 1px solid var(--line); }}
  .gw-race > div, .gw-race > div.first {{ grid-template-columns: 1fr auto; gap: 3px 12px; }}
  .gw-race .b {{ grid-column: 1 / -1; }}
  .gw-race > div.first .who {{ font-size: {FS['xl']}px; }}
  .gw-race > div.first .b {{ height: 24px; }}
  .gw-ranges > div {{ grid-template-columns: minmax(0, 1fr) auto; padding-bottom: 12px; }}
  .gw-ranges .trk {{ grid-column: 1 / -1; }}
  .gw-ranges > .hd {{ padding-bottom: 0; }}
  .gw-ranges .t.end {{ transform: translateX(-100%); }}  /* centred, it would leave the screen */
  .gw-ranges .hd > :not(.trk) {{ display: none; }}
  .gw-ranges .who {{ grid-area: 1 / 1; }} .gw-ranges .f {{ grid-area: 1 / 2; }}
  .gw-ranges .v {{ text-align: left; }}
  .gw-ranges small {{ display: inline; font-size: inherit; }}
  .gw-bar {{ grid-template-columns: 1fr 8ch 4ch; gap: 0 10px; }}
  .gw-bar .gw-trk {{ grid-column: 1 / -1; grid-row: 2; }}
  .gw-table {{ line-height: 32px !important; }}
  .gw-pair {{ padding: 5px 0; white-space: normal; }}
  .gw-table:has(.gw-pair) .rk {{ display: none; }}  /* the words need the room, and the order is the rank */
  .gw-table .wide, .gw-table tr.late {{ display: none; }}
  .gw-table-wrap:has(details[open]) .wide {{ display: table-cell; }}
  .gw-table-wrap:has(details[open]) tr.late {{ display: table-row; }}
  .gw-more {{ display: block; padding: 8px 0 2px; font-size: {FS['sm']}px; color: var(--text); }}
  .gw-more summary {{ cursor: pointer; list-style: none; display: inline-block; border: 1px solid var(--border); padding: 7px 12px; }}
  .gw-more[open] summary {{ background: var(--text); color: var(--bg); }}
  .gw-more .less, .gw-more[open] .more {{ display: none; }} .gw-more[open] .less {{ display: inline; }}
  .gw-table-wrap:has(details[open]) .gw-slide {{ display: block; color: var(--text-2); font-size: {FS['xs']}px; padding: 2px 0 4px; }}
  /* options wrap instead of running off the screen */
  [data-testid="stButtonGroup"] [role="radiogroup"], [data-testid="stButtonGroup"] [role="group"] {{ flex-wrap: wrap !important; }}
  .gw-foot span {{ display: block; }}
  .gw-foot span + span::before {{ content: ""; }}
}}
</style>
"""


def tint(fill: str) -> str:
    """A percentile fill for a table cell that carries text; the neutral step stays the page."""
    return BG if fill == PCT_SCALE[2][1] else _mix(fill, BG, 0.35)


# Altair checks every mark and axis against its schema as each is made, then the whole chart when it
# is drawn. the first round took most of a chart's time and finds nothing the second doesn't
schemapi.disable_debug_mode()


@alt.theme.register("gridiron", enable=True)
def chart_theme() -> alt.theme.ThemeConfig:
    axis = {"labelColor": TEXT_2, "titleColor": TEXT_2, "gridColor": GRID, "gridDash": [1, 3], "domain": True,
            "domainColor": BORDER, "ticks": True, "tickColor": BORDER, "tickSize": 4, "labelFont": FONT,
            "titleFont": FONT, "labelFontSize": 13, "titleFontSize": 13, "titleFontWeight": "normal",
            "labelPadding": 4, "titlePadding": 10}
    return {"config": {
        "background": BG,
        "font": FONT,
        "padding": {"left": 0, "right": 6, "top": 6, "bottom": 0},
        "view": {"stroke": None},
        "axis": axis,
        "axisX": {"grid": False},
        "axisY": {"grid": True},
        "legend": {"labelColor": TEXT_2, "titleColor": TEXT_2, "labelFont": FONT, "titleFont": FONT,
                   "orient": "top", "labelFontSize": 13},
        "title": {"color": TEXT, "font": FONT, "fontSize": 14, "anchor": "start", "fontWeight": 700},
        "text": {"color": TEXT, "font": FONT, "fontSize": 13},
        "line": {"strokeWidth": 2.5},
        "bar": {"cornerRadiusEnd": 0},
    }}
