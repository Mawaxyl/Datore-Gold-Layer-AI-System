"""Reading a client's gold layer. Every connection is read-only, and only the gold schema can be queried."""

import re
from datetime import date, datetime, time
from decimal import Decimal

import duckdb

from . import pipeline

FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|create|alter|attach|detach|copy|export|import|install|load|pragma|set|call|"
    r"read_csv|read_csv_auto|read_parquet|read_json|read_text|read_blob|glob|httpfs|duckdb_\w+)\b", re.I)


class QueryError(Exception):
    pass


def has_data(client_id: str) -> bool:
    return pipeline.warehouse_path(client_id).exists() and bool(pipeline.datasets(client_id))


def _connect(client_id):
    path = pipeline.warehouse_path(client_id)
    if not path.exists():
        raise QueryError("No data has been built yet.")
    return duckdb.connect(str(path), read_only=True)


def query(client_id: str, sql: str, params=None, limit: int = 200):
    """Runs one read-only SELECT. Returns (columns, rows)."""
    sql = sql.strip().rstrip(";").strip()
    if ";" in sql:
        raise QueryError("One statement at a time.")
    if not re.match(r"^(select|with)\b", sql, re.I):
        raise QueryError("Only SELECT queries are allowed.")
    if FORBIDDEN.search(sql):
        raise QueryError("That query uses something that is not allowed.")
    con = _connect(client_id)
    try:
        cur = con.execute(sql, params or [])
        cols = [d[0] for d in cur.description]
        rows = [[_plain(v) for v in r] for r in cur.fetchmany(limit)]
        return cols, rows
    except duckdb.Error as e:
        raise QueryError(str(e).split("\n")[0][:300]) from None
    finally:
        con.close()


def _plain(v):
    return float(v) if isinstance(v, Decimal) else v


def records(client_id, sql, params=None, limit=200):
    cols, rows = query(client_id, sql, params, limit)
    return [dict(zip(cols, r)) for r in rows]


def preview(client_id, table, limit=20):
    return query(client_id, f'select * from gold."{table}"', limit=limit)


def fmt(v):
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.strftime("%d %b %Y %H:%M")
    if isinstance(v, date):
        return v.strftime("%d %b %Y")
    if isinstance(v, time):
        return v.strftime("%H:%M")
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if isinstance(v, float):
        return f"{v:,.2f}".rstrip("0").rstrip(".") if abs(v) < 1e15 else str(v)
    if isinstance(v, int):
        return f"{v:,}"
    return str(v)


def summary(client_id):
    """For the Overview: every gold table, newest first, with totals."""
    ds = pipeline.datasets(client_id)
    if not ds:
        return None
    return {"datasets": ds, "tables": len(ds), "rows": sum(d["rows"] for d in ds),
            "health": round(sum(d["health_score"] for d in ds) / len(ds), 1),
            "latest": ds[0]["uploaded_at"], "errors": [f for f in pipeline.read_files(client_id) if f.get("error")]}
