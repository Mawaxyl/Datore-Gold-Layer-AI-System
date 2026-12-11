"""Small charts for "Ask your data", drawn as inline SVG on the server (no JavaScript library).

A chart is always built from the columns of a query that actually ran, never from numbers the AI types in.
Bars are horizontal (category names stay readable); lines are for change over time.
At most two series: blue then orange, a pair checked for colour-blind separation.
Each mark carries a <title>, which browsers show as a tooltip; the answer's table is the full table view.
"""

from datetime import date
from html import escape

from markupsafe import Markup

# fixed order, never cycled; checked with the dataviz palette validator (colour-blind separation passes;
# slots 3-6 sit below 3:1 contrast, so every chart also has a legend and the answer's table)
SERIES = ["#265BAA", "#C2410C", "#00b894", "#f2a600", "#ee7fac", "#008a17"]
MAX_GROUPS = {"bar": 4, "line": 6}
INK, MUTED, GRID = "#12224B", "#526079", "#E4E8F0"
FONT = "'Darker Grotesque', Inter, Arial, sans-serif"


def unit_for(column: str) -> str:
    c = column.lower()
    if "gbp" in c or "cost" in c or "revenue" in c or "spend" in c:
        return "£"
    if "pct" in c or "rate" in c or "percent" in c:
        return "%"
    return ""


def fmt(v: float, unit: str, compact=False, tick=False) -> str:
    sign = "-" if v < 0 else ""
    if unit == "£":
        if compact:
            return f"{sign}£{abs(v) / 1000:,.0f}K" if abs(v) >= 1000 else f"{sign}£{abs(v):,.0f}"
        return f"{sign}£{abs(v):,.0f}"
    if unit == "%":
        return f"{v:.0f}%" if tick and float(v).is_integer() else f"{v:.1f}%"
    return f"{v:,.0f}" if abs(v) >= 100 or float(v).is_integer() else f"{v:,.1f}"


def label(v) -> str:
    if isinstance(v, date):
        return v.strftime("%b %Y")
    s = str(v)
    if len(s) == 10 and s[4] == "-" and s[7] == "-":          # an ISO date that came back as text
        try:
            return date.fromisoformat(s).strftime("%b %Y")
        except ValueError:
            pass
    return s


MAX_BARS, MAX_POINTS = 15, 36


def build(columns, rows, chart_type, x_column, y_columns, title, series_column=None):
    """Turns a query result into a chart spec. Raises ValueError with a message the AI can act on.

    series_column splits each bar or line into groups (at most two, e.g. Active and Inactive), for results in
    long form: one row per x value per group."""
    if chart_type not in ("bar", "line"):
        raise ValueError("type must be 'bar' or 'line'")
    if x_column not in columns:
        raise ValueError(f"x_column '{x_column}' is not in the last query's columns: {columns}")
    y_columns = list(y_columns)[:2]
    if not y_columns:
        raise ValueError("give one or two y_columns")
    for y in y_columns:
        if y not in columns:
            raise ValueError(f"y column '{y}' is not in the last query's columns: {columns}")
    if not rows:
        raise ValueError("the last query returned no rows")
    xi = columns.index(x_column)

    def num(v, y):
        try:
            return float(v) if v is not None else 0.0
        except (TypeError, ValueError):
            raise ValueError(f"column '{y}' is not numeric") from None

    if series_column:
        if series_column not in columns or series_column in (x_column, *y_columns):
            raise ValueError(f"series_column must be another column of the last query: {columns}")
        if len(y_columns) != 1:
            raise ValueError("with series_column give exactly one y column")
        si, yi = columns.index(series_column), columns.index(y_columns[0])
        groups = list(dict.fromkeys(str(r[si]) for r in rows))
        limit = MAX_GROUPS[chart_type]
        if len(groups) > limit:
            raise ValueError(f"series_column '{series_column}' has {len(groups)} values ({', '.join(groups[:8])}); "
                             f"a {chart_type} chart shows at most {limit} groups. "
                             + ("Use a line chart (up to 6 groups) if x is time, " if chart_type == "bar" else "")
                             + f"or keep the top {limit} by total and group the rest as 'Other'")
        cats = list(dict.fromkeys(r[xi] for r in rows))
        if all(hasattr(c, "year") for c in cats if c is not None):
            cats = sorted(cats, key=lambda c: (c is None, c))
        series = [{"name": g, "values": [None] * len(cats)} for g in groups]
        for r in rows:
            vals = series[groups.index(str(r[si]))]["values"]
            k = cats.index(r[xi])
            vals[k] = (vals[k] or 0.0) + num(r[yi], y_columns[0])
        units = {unit_for(y_columns[0])}
    else:
        xs = [r[xi] for r in rows]
        if len(set(map(str, xs))) < len(xs):
            dup = next(str(x) for x in xs if xs.count(x) > 1)
            raise ValueError(f"'{dup}' appears more than once in {x_column}, so the bars would repeat. The result has "
                             "another grouping column: pass it as series_column (two groups at most), or group by "
                             f"{x_column} only")
        cats = xs
        series = [{"name": y.replace("_", " "), "values": [num(r[columns.index(y)], y) for r in rows]}
                  for y in y_columns]
        units = {unit_for(y) for y in y_columns}
    if chart_type == "bar" and len(cats) > MAX_BARS:
        raise ValueError(f"{len(cats)} bars is too many to read. Query the top 10 by size (ORDER BY the measure "
                         "DESC LIMIT 10), or group the rest as 'Other'")
    if chart_type == "line" and len(cats) > MAX_POINTS:
        raise ValueError(f"{len(cats)} points is too many: group by a longer period (week or month)")
    if len(units) > 1:
        raise ValueError("both y columns must share a unit (one axis only); draw two charts instead")
    return {"type": chart_type, "title": str(title)[:90], "x": [label(c) for c in cats],
            "series": series, "unit": units.pop()}


def _ticks(lo, hi, n=4):
    span = hi - lo or abs(hi) or 1
    raw = span / n
    mag = 10 ** len(str(int(raw))) / 10 if raw >= 1 else 0.1
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    start = (lo // step) * step
    out, t = [], start
    while t <= hi + step * 0.001:
        out.append(round(t, 6))
        t += step
    if out[-1] < hi:
        out.append(round(out[-1] + step, 6))
    return out


def _legend(series, x, y, width=620):
    """Returns (svg, rows). Wraps onto a new row when the next entry would run past the chart's width."""
    if len(series) < 2:
        return "", 0
    parts, x0, rows = [], x, 1
    for i, s in enumerate(series):
        w = 30 + 8 * len(s["name"])
        if x + w > width and x > x0:
            x, y, rows = x0, y + 20, rows + 1
        parts.append(f'<rect x="{x}" y="{y - 9}" width="10" height="10" rx="2" fill="{SERIES[i]}"/>'
                     f'<text x="{x + 15}" y="{y}" fill="{INK}" font-size="14">{escape(s["name"])}</text>')
        x += w
    return "".join(parts), rows


def render(chart) -> Markup:
    if not chart:
        return Markup("")
    return Markup(_bar(chart) if chart["type"] == "bar" else _line(chart))


def _frame(width, height, title, body, show_title=True):
    """show_title=False when the chart sits under its own heading (a dashboard tile): the title row is cropped."""
    top = 0 if show_title else 30
    heading = f'<text x="0" y="20" fill="{INK}" font-size="18" font-weight="700">{escape(title)}</text>' if show_title else ""
    return (f'<figure class="chart"><svg viewBox="0 {top} {width} {height - top}" role="img" aria-label="{escape(title)}" '
            f'style="width:100%;max-width:{width}px;height:auto;font-family:{FONT}">'
            f'{heading}{body}</svg></figure>')


def _bar(c):
    unit, series, cats = c["unit"], c["series"], c["x"]
    n_s = len(series)
    bar, gap_s, band_pad = 18, 2, 14
    band = n_s * bar + (n_s - 1) * gap_s + band_pad
    left = min(220, 12 + 8 * max(len(x) for x in cats))
    width, right = 640, 70
    legend, rows = _legend(series, left, 48)
    top = 40 + 22 * rows
    height = top + band * len(cats) + 30
    vals = [v for s in series for v in s["values"] if v is not None]
    lo, hi = min(0, min(vals)), max(0, max(vals))
    ticks = _ticks(lo, hi)
    lo, hi = min(lo, ticks[0]), max(hi, ticks[-1])
    compact = max(abs(t) for t in ticks) >= 10000
    scale = lambda v: left + (v - lo) / ((hi - lo) or 1) * (width - left - right)
    out = [legend]
    for t in ticks:
        x = scale(t)
        out.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{top - 6}" y2="{height - 26}" stroke="{GRID}" stroke-width="1"/>'
                   f'<text x="{x:.1f}" y="{height - 8}" fill="{MUTED}" font-size="13" text-anchor="middle">'
                   f'{escape(fmt(t, unit, compact=compact, tick=True))}</text>')
    zero = scale(0)
    for i, cat in enumerate(cats):
        y0 = top + i * band
        out.append(f'<text x="{left - 8}" y="{y0 + (band - band_pad) / 2 + 5:.1f}" fill="{INK}" font-size="15" '
                   f'text-anchor="end">{escape(cat[:28])}</text>')
        for j, s in enumerate(series):
            v = s["values"][i]
            if v is None:
                continue
            y = y0 + j * (bar + gap_s)
            x1, x2 = sorted((zero, scale(v)))
            w = max(x2 - x1, 1)
            r = min(4, w / 2)
            # rounded at the data end, square at the baseline
            if v >= 0:
                path = (f"M{x1:.1f},{y} H{x2 - r:.1f} Q{x2:.1f},{y} {x2:.1f},{y + r} V{y + bar - r} "
                        f"Q{x2:.1f},{y + bar} {x2 - r:.1f},{y + bar} H{x1:.1f} Z")
                tx, anchor = x2 + 6, "start"
            else:
                path = (f"M{x2:.1f},{y} H{x1 + r:.1f} Q{x1:.1f},{y} {x1:.1f},{y + r} V{y + bar - r} "
                        f"Q{x1:.1f},{y + bar} {x1 + r:.1f},{y + bar} H{x2:.1f} Z")
                tx, anchor = x1 - 6, "end"
            out.append(f'<path d="{path}" fill="{SERIES[j]}"><title>{escape(cat)}, {escape(s["name"])}: '
                       f'{escape(fmt(v, unit))}</title></path>'
                       f'<text x="{tx:.1f}" y="{y + bar - 4}" fill="{INK}" font-size="14" text-anchor="{anchor}">'
                       f'{escape(fmt(v, unit))}</text>')
    out.append(f'<line x1="{zero:.1f}" x2="{zero:.1f}" y1="{top - 6}" y2="{height - 26}" stroke="{MUTED}" stroke-width="1"/>')
    return _frame(width, height, c["title"], "".join(out), c.get("show_title", True))


def _line(c):
    unit, series, cats = c["unit"], c["series"], c["x"]
    legend, rows = _legend(series, 64, 48)
    width, left, right, top, bottom = 640, 64, 110, 40 + 22 * rows, 34
    height = top + 226
    vals = [v for s in series for v in s["values"] if v is not None]
    lo, hi = min(vals), max(vals)
    if lo >= 0 and all(float(v).is_integer() for v in vals):
        lo = 0                                       # counts start at zero, so a change of 1 doesn't look huge
    lo = 0 if lo >= 0 and lo < (hi - lo) * 2 else lo
    ticks = _ticks(lo, hi)
    lo, hi = ticks[0], ticks[-1]
    compact = max(abs(t) for t in ticks) >= 10000
    sx = lambda i: left + (i / max(len(cats) - 1, 1)) * (width - left - right)
    sy = lambda v: top + (1 - (v - lo) / ((hi - lo) or 1)) * (height - top - bottom)
    out = [legend]
    for t in ticks:
        y = sy(t)
        out.append(f'<line x1="{left}" x2="{width - right}" y1="{y:.1f}" y2="{y:.1f}" stroke="{GRID}" stroke-width="1"/>'
                   f'<text x="{left - 8}" y="{y + 5:.1f}" fill="{MUTED}" font-size="13" text-anchor="end">'
                   f'{escape(fmt(t, unit, compact=compact, tick=True))}</text>')
    step = -(-len(cats) // 6)                      # at most about six labels, so they never overlap
    last_shown = (len(cats) - 1) // step * step
    for i, cat in enumerate(cats):
        if i % step == 0 or (i == len(cats) - 1 and i - last_shown >= max(2, step * 0.7)):
            out.append(f'<text x="{sx(i):.1f}" y="{height - 10}" fill="{MUTED}" font-size="13" text-anchor="middle">'
                       f'{escape(cat)}</text>')
    for j, s in enumerate(series):
        runs, run = [], []
        for i, v in enumerate(s["values"]):          # a missing month breaks the line rather than dropping to 0
            if v is None:
                runs, run = runs + ([run] if run else []), []
            else:
                run.append(f"{sx(i):.1f},{sy(v):.1f}")
        for r in runs + ([run] if run else []):
            out.append(f'<polyline points="{" ".join(r)}" fill="none" stroke="{SERIES[j]}" stroke-width="2" '
                       f'stroke-linejoin="round" stroke-linecap="round"/>')
        for i, v in enumerate(s["values"]):
            if v is None:
                continue
            out.append(f'<circle cx="{sx(i):.1f}" cy="{sy(v):.1f}" r="4" fill="{SERIES[j]}" stroke="#fff" stroke-width="2">'
                       f'<title>{escape(cats[i])}, {escape(s["name"])}: {escape(fmt(v, unit))}</title></circle>')
        last = next((v for v in reversed(s["values"]) if v is not None), None)
        if last is None or len(series) > 4:          # with many lines the legend and table carry the values
            continue
        out.append(f'<text x="{sx(len(cats) - 1) + 10:.1f}" y="{sy(last) + 5:.1f}" fill="{INK}" font-size="14">'
                   f'{escape(fmt(last, unit))}</text>')
    return _frame(width, height, c["title"], "".join(out), c.get("show_title", True))
