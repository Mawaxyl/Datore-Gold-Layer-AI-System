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
    "gold.gold_employees": "One row per employee (no names): employee_id, job_title, site_code, site_name, "
        "hourly_rate, start_date, status_as_sent (the client's own wording), status_group ('Active', 'Inactive', "
        "'Not stated' or 'Other'). Use status_group for active vs inactive / leavers questions.",
    "gold.gold_absence_days": "One row per person per day absent: employee_id, absence_date, month, reason, site_code.",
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

def people(client_id: str):
    """Headcount figures from the employee list, for clients who have sent People (HR) data."""
    try:
        status = records(client_id, """
            select status_group, count(*) as people from gold.gold_employees group by 1 order by people desc""")
    except QueryError:
        return None
    if not status:
        return None
    roles = records(client_id, """
        select coalesce(job_title, 'Not stated') as job_title, count(*) as people,
               count(*) filter (where status_group = 'Active') as active
        from gold.gold_employees group by 1 order by people desc limit 8""")
    sites = records(client_id, """
        select coalesce(site_name, site_code, 'Not stated') as site, count(*) filter (where status_group = 'Active') as active,
               count(*) as people
        from gold.gold_employees group by 1 order by active desc, people desc limit 8""")
    absence = records(client_id, """
        select month, count(*) as days, count(distinct employee_id) as people
        from gold.gold_absence_days group by month order by month desc limit 1""")
    by = {r["status_group"]: r["people"] for r in status}
    return {"total": sum(by.values()), "active": by.get("Active", 0), "inactive": by.get("Inactive", 0),
            "other": by.get("Not stated", 0) + by.get("Other", 0), "status": status,
            "roles": roles if any(r["job_title"] != "Not stated" for r in roles) else [],
            "sites": sites if any(r["site"] != "Not stated" for r in sites) else [],
            "absence": absence[0] if absence else None}


def health(client_id: str):
    try:
        return records(client_id, """
            select source_system, check_name, issue_count, total_records, health_pct
            from gold.gold_data_health order by health_pct""")
    except QueryError:
        return []


def overview(client_id: str):
    """Everything the Overview screen shows. Contract figures need contracts, sites and clockings or shifts;
    headcount needs only the employee list. Whatever the data supports is shown."""
    out = {"people": people(client_id), "contracts_view": contracts_overview(client_id), "health": health(client_id)}
    h = out["health"]
    out["health_avg"] = sum(x["health_pct"] for x in h) / len(h) if h else None
    out["health_low"] = sum(1 for x in h if x["health_pct"] < 80)
    return out


def contracts_overview(client_id: str):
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
    if not t_now["revenue"]:
        return None     # no contract values sent yet, so contract figures can't be shown
    margin = lambda t: 100 * (t["revenue"] - (t["labour"] or 0)) / t["revenue"] if t and t["revenue"] else None
    return {
        "latest": latest, "prev": prev, "contracts": contracts,
        "agency_now": t_now["agency"], "agency_prev": t_prev["agency"] if t_prev else None,
        "margin_now": margin(t_now), "margin_prev": margin(t_prev) if t_prev else None,
        "worst_site": worst_site, "health": health,
        "health_avg": sum(h["health_pct"] for h in health) / len(health) if health else None,
        "health_low": sum(1 for h in health if h["health_pct"] < 80),
        "jump": jump[0] if jump and jump[0]["ratio"] and jump[0]["ratio"] >= 1.3 else None,
    }
