"""Chart builders shared by pages, so polish lives in one place (theme.chart_theme sets chrome)."""

import altair as alt
import numpy as np
import pandas as pd

import theme

BAR = "#5F6A7D"  # neutral per-game bars; the accent line carries the trend
# categorical slots for 2-4 compared players: the reference palette's first four dark
# steps, which pass the adjacent-pair colour-vision checks in that order
SERIES = ["#338CED", "#E76624", "#00A888", "#D28E05"]


def by_game(g: pd.DataFrame, value: str, label: str, rolling: str, rolling_label: str,
            tooltip: list, height: int = 260) -> alt.LayerChart:
    """Bars per game with a rolling line. `g` needs a `game` label "week|opponent"."""
    order = g["game"].tolist()
    x = alt.X("game:N", sort=order, title=None,
              axis=alt.Axis(labelAngle=0, labelExpr="split(datum.label, '|')", labelFontSize=11,
                            labelOverlap="parity", labelLineHeight=13))
    base = alt.Chart(g)
    bars = base.mark_bar(color=BAR, width={"band": 0.62}).encode(
        x=x, y=alt.Y(f"{value}:Q", title=label), tooltip=tooltip)
    line = base.mark_line(color=theme.ACCENT, point=alt.OverlayMarkDef(color=theme.ACCENT, size=40)).encode(
        x=x, y=alt.Y(f"{rolling}:Q", title=label), tooltip=tooltip)
    zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color=theme.AXIS).encode(y="y:Q")
    return (zero + bars + line).properties(height=height)


def legend_html(items: list[tuple[str, str]], note: str = "") -> str:
    spans = "".join(f'<span><i style="background:{c}"></i>{lab}</span>' for c, lab in items)
    return f'<div class="gw-legend">{spans}{f"<span>· {note}</span>" if note else ""}</div>'


def standouts(d: pd.DataFrame, x: str, y: str, n: int, x_up: bool = True, y_up: bool = True) -> set:
    """Rows farthest from the median point in standard units, plus each axis leader."""
    if d.empty:
        return set()
    zx = (d[x] - d[x].median()) / (d[x].std() or 1)
    zy = (d[y] - d[y].median()) / (d[y].std() or 1)
    out = set(np.hypot(zx, zy).nlargest(max(n - 2, 0)).index)
    out |= {((1 if x_up else -1) * d[x]).idxmax(), ((1 if y_up else -1) * d[y]).idxmax()}
    return out


def scatter(d: pd.DataFrame, x: str, y: str, x_title: str, y_title: str, color: str, label: str,
            tooltip: list, select: alt.Parameter | None = None, height: int = 400,
            reverse_y: bool = False, quadrants: tuple[str, str] | None = None) -> alt.LayerChart:
    """Dots in identity colours, dashed median lines labelled "median", direct labels.

    `label` names a column holding text for the points worth naming (empty elsewhere).
    `quadrants` optionally names the best corner (top-right) and worst (bottom-left).
    """
    mx, my = d[x].median(), d[y].median()
    xs = alt.X(f"{x}:Q", title=x_title, scale=alt.Scale(zero=False, nice=True),
               axis=alt.Axis(grid=True))
    ys = alt.Y(f"{y}:Q", title=y_title, scale=alt.Scale(zero=False, nice=True, reverse=reverse_y))
    base = alt.Chart(d)
    dots = base.mark_circle(size=100, opacity=0.95, stroke=theme.BG, strokeWidth=1.5).encode(
        x=xs, y=ys, color=alt.Color(f"{color}:N", scale=None), tooltip=tooltip)
    if select is not None:
        dots = dots.add_params(select)
    text = base.transform_filter(f"datum['{label}'] != ''").mark_text(
        align="left", dx=8, dy=-6, fontSize=11, color=theme.TEXT).encode(x=xs, y=ys, text=f"{label}:N")
    med = alt.Chart(pd.DataFrame({"x": [mx], "y": [my], "t": ["median"]}))
    rule = dict(color=theme.TEXT_2, strokeDash=[4, 4], opacity=0.6)
    vline = med.mark_rule(**rule).encode(x="x:Q")
    hline = med.mark_rule(**rule).encode(y="y:Q")
    vtag = med.mark_text(align="left", baseline="top", dx=4, dy=2, fontSize=10, color=theme.TEXT_2).encode(
        x="x:Q", y=alt.value(0), text="t:N")
    layers = [vline, hline, vtag, dots, text]
    if quadrants:
        q = pd.DataFrame({"t": list(quadrants)})
        best = alt.Chart(q.iloc[[0]]).mark_text(align="right", baseline="top", fontSize=11, fontWeight=600,
                                                color=theme.TEXT_2).encode(
            x=alt.value("width"), y=alt.value(0), text="t:N")
        worst = alt.Chart(q.iloc[[1]]).mark_text(align="left", baseline="bottom", fontSize=11, fontWeight=600,
                                                 color=theme.TEXT_2).encode(
            x=alt.value(0), y=alt.value("height"), text="t:N")
        layers += [best, worst]
    return alt.layer(*layers).properties(height=height)


def trend(d: pd.DataFrame, x: str, y: str, series: str, order: list[str], x_title: str,
          y_title: str, tooltip: list, height: int = 280) -> alt.LayerChart:
    """One line per series in the fixed categorical order, labelled at its last point."""
    d = d.reset_index(drop=True)  # frames concatenated per series share index values
    colors = alt.Scale(domain=order, range=SERIES[:len(order)])
    base = alt.Chart(d)
    lines = base.mark_line(point=alt.OverlayMarkDef(size=30)).encode(
        x=alt.X(f"{x}:Q", title=x_title, axis=alt.Axis(tickMinStep=1, format="d")),
        y=alt.Y(f"{y}:Q", title=y_title),
        # identity comes from the direct labels and the page's legend, not a chart legend
        color=alt.Color(f"{series}:N", scale=colors, sort=order, legend=None), tooltip=tooltip)
    last = d.loc[d.groupby(series)[x].idxmax()].sort_values(y, ascending=False).copy()
    # end labels that would overlap are pushed apart vertically, keeping their order
    gap = 0.07 * ((d[y].max() - d[y].min()) or 1)
    ys = last[y].tolist()
    for i in range(1, len(ys)):
        ys[i] = min(ys[i], ys[i - 1] - gap)
    last["label_y"] = ys
    # labels in text ink; the line beside each carries the colour
    labels = alt.Chart(last).mark_text(align="left", dx=8, fontSize=11, color=theme.TEXT).encode(
        x=f"{x}:Q", y="label_y:Q", text=f"{series}:N")
    zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color=theme.AXIS).encode(y="y:Q")
    return (zero + lines + labels).properties(height=height)
