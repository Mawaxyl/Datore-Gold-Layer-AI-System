"""Reading a client's gold layer. Every connection is read-only."""

import re
from decimal import Decimal

import duckdb

from . import pipeline

GOLD_TABLES = {
    "gold.gold_contract_month": "One row per contract per month: client_name (the end client), revenue_gbp, "
        "labour_budget_gbp, direct_labour_gbp, agency_labour_gbp, total_labour_gbp, budget_variance_gbp "
        "(negative = over budget), labour_margin_pct, agency_hours_pct. Key: contract_id, month.",
    "gold.gold_site_month_workforce": "One row per site per month: site_name, contract_id, shifts_scheduled, "
        "shifts_direct, shifts_agency, shifts_unfilled, fill_rate_pct, agency_shift_pct, headcount, "
        "absence_days, absence_rate_pct. Key: site_code, month.",
    "gold.gold_data_health": "One row per data check on the latest upload: source_system, check_name, "
        "issue_count, total_records, health_pct.",
    "gold.metric_definitions": "The agreed definition and formula of each metric: metric, definition, formula, grain.",
}

FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|create|alter|attach|detach|copy|export|import|install|load|pragma|set|call|"
    r"read_csv|read_parquet|read_json|glob|httpfs)\b|\b(bronze|silver)\.", re.I)


class QueryError(Exception):
    pass


def has_data(client_id: str) -> bool:
    return pipeline.warehouse_path(client_id).exists()


def _connect(client_id):
    path = pipeline.warehouse_path(client_id)
    if not path.exists():
        raise QueryError("No data yet. Upload your exports first.")
    return duckdb.connect(str(path), read_only=True)


def query(client_id: str, sql: str, params=None, limit: int = 200):
    """Runs one read-only SELECT against the client's gold tables. Returns (columns, rows)."""
    statement = sql.strip().rstrip(";").strip()
    if ";" in statement:
        raise QueryError("Only one statement at a time.")
    if not re.match(r"^(select|with)\b", statement, re.I):
        raise QueryError("Only SELECT queries are allowed.")
    if FORBIDDEN.search(statement):
        raise QueryError("That query uses something that is not allowed. Use the gold tables only.")
    con = _connect(client_id)
    try:
        cur = con.execute(statement, params or [])
        cols = [d[0] for d in cur.description]
        rows = cur.fetchmany(limit)
        # Money columns come back as Decimal; plain floats are easier to format and to send to the AI.
        return cols, [[float(v) if isinstance(v, Decimal) else v for v in r] for r in rows]
    except duckdb.Error as e:
        raise QueryError(str(e).splitlines()[0]) from None
    finally:
        con.close()


def records(client_id, sql, params=None):
    cols, rows = query(client_id, sql, params)
    return [dict(zip(cols, r)) for r in rows]


# ---------- the Overview screen ----------

def overview(client_id: str):
    months = records(client_id, "select distinct month from gold.gold_contract_month order by month desc limit 2")
    if not months:
        return None
    latest = months[0]["month"]
    prev = months[1]["month"] if len(months) > 1 else None
    contracts = records(client_id, """
        select client_name, revenue_gbp, total_labour_gbp, agency_labour_gbp, labour_margin_pct, budget_variance_gbp
        from gold.gold_contract_month where month = ? order by client_name""", [latest])
    totals = records(client_id, """
        select month, sum(revenue_gbp) as revenue, sum(total_labour_gbp) as labour, sum(agency_labour_gbp) as agency
        from gold.gold_contract_month group by month order by month desc limit 2""")
    sites = records(client_id, """
        select site_name, month, absence_rate_pct, agency_shift_pct
        from gold.gold_site_month_workforce where month in (?, ?)""", [latest, prev or latest])
    health = records(client_id, """
        select source_system, check_name, issue_count, total_records, health_pct
        from gold.gold_data_health order by health_pct""")
    # The biggest month-on-month jump in agency spend: the headline alert.
    jump = records(client_id, """
        with x as (
          select client_name, month, agency_labour_gbp,
                 lag(agency_labour_gbp) over (partition by contract_id order by month) as prev_agency
          from gold.gold_contract_month)
        select client_name, agency_labour_gbp, prev_agency, agency_labour_gbp / nullif(prev_agency, 0) as ratio
        from x where month = ? and prev_agency is not null order by ratio desc limit 1""", [latest])
    # The site whose absence rose most.
    worst_site = None
    if prev:
        worst = records(client_id, """
            select n.site_name, n.absence_rate_pct as now, p.absence_rate_pct as before
            from gold.gold_site_month_workforce n join gold.gold_site_month_workforce p
              on p.site_code = n.site_code and p.month = ?
            where n.month = ? order by n.absence_rate_pct - p.absence_rate_pct desc limit 1""", [prev, latest])
        worst_site = worst[0] if worst else None
    t_now = totals[0]
    t_prev = totals[1] if len(totals) > 1 else None
    margin = lambda t: 100 * (t["revenue"] - t["labour"]) / t["revenue"]
    return {
        "latest": latest, "prev": prev, "contracts": contracts,
        "agency_now": t_now["agency"], "agency_prev": t_prev["agency"] if t_prev else None,
        "margin_now": margin(t_now), "margin_prev": margin(t_prev) if t_prev else None,
        "worst_site": worst_site, "health": health,
        "health_avg": sum(h["health_pct"] for h in health) / len(health) if health else None,
        "health_low": sum(1 for h in health if h["health_pct"] < 80),
        "jump": jump[0] if jump and jump[0]["ratio"] and jump[0]["ratio"] >= 1.3 else None,
    }
