"""Dashboards: saved sets of tiles over one client's gold tables.

A tile is a small spec, never a picture: its own read-only SELECT plus how to show the result. Tiles are run
again every time the dashboard is opened, so a new upload updates the numbers without asking again.

Tile kinds:
  kpi    one row; value_column is the number shown; optional compare_column (e.g. last month) gives the change
  chart  bar or line, from x_column, y_columns and an optional series_column (see charts.build)
  table  up to 10 rows, as returned
"""

from . import charts, gold

MAX_TILES = 8
KINDS = ("kpi", "chart", "table")


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _evaluate(client_id, tile):
    """Runs one tile. Returns what the screen needs, or raises ValueError / gold.QueryError."""
    cols, rows = gold.query(client_id, tile["sql"], limit=200)
    kind = tile["kind"]
    if kind == "kpi":
        if not rows:
            raise ValueError("the query returned no rows; a number tile needs exactly one row")
        if len(rows) > 1:
            raise ValueError(f"the query returned {len(rows)} rows; a number tile needs exactly one row")
        vc = tile.get("value_column") or next((c for c, v in zip(cols, rows[0]) if _num(v)), None)
        if vc not in cols:
            raise ValueError(f"value_column '{vc}' is not one of the query's columns: {cols}")
        value = rows[0][cols.index(vc)]
        if value is not None and not _num(value):
            raise ValueError(f"value_column '{vc}' is not a number")
        unit = tile.get("unit") if tile.get("unit") in ("£", "%", "") else charts.unit_for(vc)
        out = {"value": None if value is None else charts.fmt(float(value), unit), "change": None}
        cc = tile.get("compare_column")
        if cc:
            if cc not in cols:
                raise ValueError(f"compare_column '{cc}' is not one of the query's columns: {cols}")
            prev = rows[0][cols.index(cc)]
            if _num(prev) and _num(value):
                out["compare"] = charts.fmt(float(prev), unit)
                out["compare_label"] = tile.get("compare_label") or "previous"
                if prev:
                    out["change"] = round(100 * (value - prev) / abs(prev), 1)
        return out
    if kind == "chart":
        spec = charts.build(cols, rows, tile.get("chart_type") or "bar", tile.get("x_column"),
                            tile.get("y_columns") or [], tile.get("title") or "", tile.get("series_column") or None)
        spec["show_title"] = False          # the tile's own heading already names it
        return {"chart": spec}
    if kind == "table":
        return {"columns": [c.replace("_", " ") for c in cols], "rows": [[gold.fmt(v) for v in r] for r in rows[:10]]}
    raise ValueError(f"kind must be one of {KINDS}")


def make_tile(client_id, spec: dict) -> dict:
    """Checks a new tile by running it once. Returns the stored tile; raises ValueError with a message the
    AI (or a person) can act on."""
    kind = spec.get("kind")
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}")
    title = str(spec.get("title") or "").strip()[:80]
    if not title:
        raise ValueError("give the tile a short title")
    tile = {"kind": kind, "title": title, "sql": str(spec.get("sql") or "").strip()}
    for k in ("value_column", "compare_column", "compare_label", "unit", "chart_type", "x_column", "series_column",
              "note"):
        if spec.get(k) not in (None, ""):
            tile[k] = str(spec[k])[:120]
    if spec.get("y_columns"):
        tile["y_columns"] = [str(y) for y in spec["y_columns"]][:2]
    try:
        _evaluate(client_id, tile)
    except gold.QueryError as e:
        raise ValueError(f"the query failed: {e}") from None
    return tile


def view(client_id, tiles):
    """Every tile run now, for the screen. A tile that no longer works shows why, and the rest still show."""
    out = []
    for i, t in enumerate(tiles):
        item = {"i": i, "kind": t["kind"], "title": t["title"], "sql": t["sql"], "note": t.get("note")}
        try:
            item.update(_evaluate(client_id, t))
        except (ValueError, gold.QueryError) as e:
            item["error"] = str(e)
        out.append(item)
    return out
