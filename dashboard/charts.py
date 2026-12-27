"""Chart builders shared by pages, so polish lives in one place (theme.chart_theme sets chrome).

One reading rule: the subject is the bright line or mark, everyone else is thin and grey.
"""

import altair as alt
import numpy as np
import pandas as pd

import theme

# 2-4 compared players, where no one is the subject. none is the blue or orange that mean
# above and below; the closest pair stays distinct under every simulated colour vision
SERIES = ["#E8E8E8", "#E3B53C", "#3FBFA0", "#C78BFF"]
DASHES = [[1, 0], [6, 3], [2, 2], [10, 3, 2, 3]]


def week_axis(last: int, title: str | None = None) -> alt.X:
    return alt.X("week:Q", title=title, scale=alt.Scale(domain=[1, max(last, 2)], nice=False),
                 axis=alt.Axis(tickMinStep=1, format="d", labelExpr="'W' + datum.label", labelOverlap="parity",
                               labelSeparation=8))


def spread(values: list[float], gap: float) -> list[float]:
    """Label positions, highest first, pushed apart so none overlap."""
    out = list(values)
    for i in range(1, len(out)):
        out[i] = min(out[i], out[i - 1] - gap)
    return out


def cumulative(d: pd.DataFrame, named: list[str], last: int, y_title: str, height: int = 300,
               fmt: str = ".0f") -> alt.LayerChart:
    """Running totals as step lines: `named` ids bright and labelled at the end (the first is
    the subject), the rest a grey field. Two names mean the subject against the best of the
    others, and the label says so. `d` has id, name, week and cum."""
    tip = [alt.Tooltip("name:N", title="Player"), alt.Tooltip("week:Q", title="Through week"),
           alt.Tooltip("cum:Q", title=y_title, format=".1f")]
    x, y = week_axis(last), alt.Y("cum:Q", title=y_title, axis=alt.Axis(tickCount=6))
    in_front = d["id"].isin(named)
    field = alt.Chart(d[~in_front]).mark_line(interpolate="step-after", color="#5E5E5E", strokeWidth=1).encode(
        x=x, y=y, detail="id:N", tooltip=tip)
    front = d[in_front].assign(lead=d["id"] == named[0])
    lines = alt.Chart(front).mark_line(interpolate="step-after").encode(
        x=x, y=y, detail="id:N", tooltip=tip,
        color=alt.condition("datum.lead", alt.value(theme.TEXT), alt.value(theme.TEXT_2)),
        strokeWidth=alt.condition("datum.lead", alt.value(3), alt.value(1.5)))
    ends = front[front["week"] == last].sort_values("cum", ascending=False)
    ends = ends.assign(at=spread(ends["cum"].tolist(), 0.075 * ((d["cum"].max() - d["cum"].min()) or 1)),
                       text=[f"{n.split(' ', 1)[-1]} {v:{fmt}}" for n, v in zip(ends["name"], ends["cum"])])
    if len(named) == 2 and len(ends) == 2:
        subject = ends.set_index("id").at[named[0], "cum"]
        ends["text"] = [t if i == named[0] else f"{'best' if v >= subject else 'next'}: {t}"
                        for i, v, t in zip(ends["id"], ends["cum"], ends["text"])]
    # labels are pushed apart where lines finish together, so a thin leader ties each to its own line
    leaders = alt.Chart(ends).mark_rule(color=theme.FIELD, xOffset=2, x2Offset=17).encode(
        x="week:Q", x2="week:Q", y="cum:Q", y2="at:Q")
    labels = alt.Chart(ends).mark_text(align="left", dx=21).encode(x="week:Q", y="at:Q", text="text:N")
    zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color=theme.AXIS).encode(y="y:Q")
    return (field + zero + lines + leaders + labels).properties(height=height)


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
            reverse_y: bool = False) -> alt.LayerChart:
    """Dots in identity colours, dashed median lines labelled "median", direct labels.

    `label` names a column holding text for the points worth naming (empty elsewhere).
    """
    mx, my = d[x].median(), d[y].median()
    xs = alt.X(f"{x}:Q", title=x_title, scale=alt.Scale(zero=False, nice=True),
               axis=alt.Axis(grid=True, labelOverlap="greedy", labelFlush=True, tickCount=alt.expr("ceil(width/110)")))
    ys = alt.Y(f"{y}:Q", title=y_title, scale=alt.Scale(zero=False, nice=True, reverse=reverse_y))
    base = alt.Chart(d)
    dots = base.mark_circle(size=100, opacity=1, stroke=theme.BG, strokeWidth=1.5).encode(
        x=xs, y=ys, color=alt.Color(f"{color}:N", scale=None), tooltip=tooltip)
    if select is not None:
        dots = dots.add_params(select)
    # a name near the right edge runs back over the plot, or it would be cut off
    edge = d[x].min() + 0.85 * (d[x].max() - d[x].min())
    named = base.transform_filter(f"datum['{label}'] != ''")
    text = [named.transform_filter(f"datum['{x}'] {side} {edge}").mark_text(
        align=align, dx=dx, dy=-6, fontSize=13, color=theme.TEXT).encode(x=xs, y=ys, text=f"{label}:N")
        for side, align, dx in (("<=", "left", 8), (">", "right", -8))]
    med = alt.Chart(pd.DataFrame({"x": [mx], "y": [my], "t": ["median"]}))
    rule = dict(color=theme.TEXT_2, strokeDash=[4, 4], opacity=0.6)
    vline = med.mark_rule(**rule).encode(x="x:Q")
    hline = med.mark_rule(**rule).encode(y="y:Q")
    vtag = med.mark_text(align="left", baseline="top", dx=4, dy=2, fontSize=13, color=theme.TEXT_2).encode(
        x="x:Q", y=alt.value(0), text="t:N")
    layers = [vline, hline, vtag, dots, *text]
    return alt.layer(*layers).properties(height=height)


def trend(d: pd.DataFrame, x: str, y: str, series: str, order: list[str], x_title: str,
          y_title: str, tooltip: list, height: int = 280) -> alt.LayerChart:
    """One line per series in the fixed categorical order, labelled at its last point."""
    d = d.reset_index(drop=True)  # frames concatenated per series share index values
    colors = alt.Scale(domain=order, range=SERIES[:len(order)])
    base = alt.Chart(d)
    xs = alt.X(f"{x}:Q", title=x_title, scale=alt.Scale(domain=[int(d[x].min()), int(d[x].max())], nice=False),
               axis=alt.Axis(tickMinStep=1, format="d", labelOverlap="parity"))
    ys = alt.Y(f"{y}:Q", title=y_title)
    # identity comes from the dash, the direct label and the page's legend, not colour alone
    lines = base.mark_line().encode(
        x=xs, y=ys, tooltip=tooltip, color=alt.Color(f"{series}:N", scale=colors, sort=order, legend=None),
        strokeDash=alt.StrokeDash(f"{series}:N", scale=alt.Scale(domain=order, range=DASHES[:len(order)]), legend=None))
    dots = base.mark_circle(size=34, opacity=1).encode(
        x=xs, y=ys, tooltip=tooltip, color=alt.Color(f"{series}:N", scale=colors, sort=order, legend=None))
    last = d.loc[d.groupby(series)[x].idxmax()].sort_values(y, ascending=False).copy()
    last["label_y"] = spread(last[y].tolist(), 0.08 * ((d[y].max() - d[y].min()) or 1))
    # labels in text ink; the line beside each carries the colour
    # all at the right edge: a season that ended early would otherwise be named on top of a line
    last["edge"] = d[x].max()
    labels = alt.Chart(last).mark_text(align="left", dx=8, color=theme.TEXT).encode(
        x="edge:Q", y="label_y:Q", text=f"{series}:N")
    zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color=theme.AXIS).encode(y="y:Q")
    return (zero + lines + dots + labels).properties(height=height)
