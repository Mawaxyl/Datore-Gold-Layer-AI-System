"""Turning mapped files into the standard files the cleaning layer reads.

Handles the formats real exports come in: UK and ISO dates, separate date and time columns, times past
midnight, £ signs and commas, negative amounts in brackets, cover types written in different words.
Rows that cannot be read are skipped and counted, never guessed.
"""

import csv
import io
from datetime import date, datetime, time, timedelta

from .standard_model import STANDARD_FILES

DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%Y/%m/%d", "%d %b %Y", "%d %B %Y",
                "%d-%b-%Y", "%d-%b-%y"]
TIME_FORMATS = ["%H:%M", "%H:%M:%S", "%H.%M", "%I:%M %p", "%I:%M%p"]


def parse_date(v) -> date | None:
    v = (v or "").strip()
    if not v:
        return None
    for f in DATE_FORMATS:
        try:
            return datetime.strptime(v, f).date()
        except ValueError:
            pass
    dt = parse_datetime(v)
    return dt.date() if dt else None


def parse_time(v) -> time | None:
    v = (v or "").strip()
    for f in TIME_FORMATS:
        try:
            return datetime.strptime(v, f).time()
        except ValueError:
            pass
    return None


def parse_datetime(v) -> datetime | None:
    v = (v or "").strip().replace("T", " ")
    if not v:
        return None
    if "." in v and v.count(":") == 2:                 # drop fractional seconds
        v = v.split(".")[0]
    for df in DATE_FORMATS:
        for tf in TIME_FORMATS:
            try:
                return datetime.strptime(v, f"{df} {tf}")
            except ValueError:
                pass
    return None


def parse_money(v) -> float | None:
    v = (v or "").strip().replace("£", "").replace(",", "").replace(" ", "")
    if not v:
        return None
    neg = v.startswith("(") and v.endswith(")")
    try:
        n = float(v.strip("()"))
    except ValueError:
        return None
    return -n if neg else n


def cover_type(v, assigned) -> str:
    t = (v or "").strip().lower()
    if any(k in t for k in ("agency", "temp", "contractor", "external")):
        return "Agency"
    if any(k in t for k in ("unfilled", "open", "vacant", "uncovered", "missed")):
        return "Unfilled"
    if any(k in t for k in ("direct", "own", "internal", "filled", "covered", "employee")):
        return "Direct"
    return "Direct" if (assigned or "").strip() else "Unfilled"


def _rows(content: bytes):
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("latin-1")
    reader = csv.reader(io.StringIO(text))
    headers = [h.strip() for h in next(reader, [])]
    return headers, [r for r in reader if any(c.strip() for c in r)]


def standard_rows(dataset: str, mapping: dict, content: bytes):
    """Applies one file's mapping. Returns (rows in the standard file's column order, rows skipped)."""
    headers, rows = _rows(content)
    idx = {f: headers.index(col) for f, col in mapping.items() if col in headers}
    out, skipped = [], 0

    def get(r, f):
        i = idx.get(f)
        return r[i].strip() if i is not None and i < len(r) else ""

    for n, r in enumerate(rows, 1):
        row = _convert(dataset, lambda f: get(r, f), n)
        if row is None:
            skipped += 1
        else:
            out.append(row)
    return out, skipped


def _convert(ds, g, n):
    if ds == "clockings":
        ref, site = g("employee_ref"), g("site")
        cin = parse_datetime(g("clock_in"))
        day = parse_date(g("work_date"))
        if cin is None and day and parse_time(g("clock_in")):
            cin = datetime.combine(day, parse_time(g("clock_in")))
        if not (ref and site and cin):
            return None
        cout = parse_datetime(g("clock_out"))
        if cout is None and parse_time(g("clock_out")):
            cout = datetime.combine(cin.date(), parse_time(g("clock_out")))
        if cout is not None and cout < cin:              # worked past midnight
            cout += timedelta(days=1)
        fmt = "%d/%m/%Y %H:%M"
        return [ref, g("employee_name"), site, cin.strftime(fmt), cout.strftime(fmt) if cout else ""]
    if ds == "employees":
        eid, rate_text = g("employee_id"), g("hourly_rate")
        rate = parse_money(rate_text) if rate_text else None
        if not eid:
            return None
        if rate_text and (rate is None or not (1 <= rate <= 300)):   # a rate outside £1-£300 an hour is a misread
            return None
        sd = parse_date(g("start_date"))
        return [eid, g("full_name"), g("job_title"), g("base_site"), f"{rate:.2f}" if rate is not None else "",
                sd.isoformat() if sd else "", g("status")]
    if ds == "absence":
        eid, a = g("employee_id"), parse_date(g("absence_start"))
        if not (eid and a):
            return None
        b = parse_date(g("absence_end")) or a
        return [eid, a.isoformat(), max(a, b).isoformat(), g("reason")]
    if ds == "contracts":
        cid, value = g("contract_id"), parse_money(g("monthly_value_gbp"))
        if not cid or value is None:
            return None
        budget = parse_money(g("monthly_labour_budget_gbp"))
        return [cid, g("client_name") or cid, f"{value:.2f}", f"{budget:.2f}" if budget is not None else ""]
    if ds == "sites":
        code, cid = g("site_code"), g("contract_id")
        if not (code and cid):
            return None
        return [code, g("site_name") or code, cid]
    if ds == "agency_invoices":
        site, wk, amount = g("site_code"), parse_date(g("week_commencing")), parse_money(g("amount_gbp"))
        if not (site and wk) or amount is None:
            return None
        hours = parse_money(g("hours"))
        return [g("invoice_no") or f"ROW-{n}", site, wk.isoformat(), f"{hours:.2f}" if hours is not None else "0",
                f"{amount:.2f}"]
    if ds == "shifts":
        site, d = g("site_code"), parse_date(g("shift_date"))
        st, et = parse_time(g("start_time")), parse_time(g("end_time"))
        if not (site and d and st and et):
            return None
        assigned = g("assigned_employee_id")
        ctype = cover_type(g("cover_type"), assigned)
        return [g("shift_id") or f"ROW-{n}", site, d.isoformat(), g("shift_name"), st.strftime("%H:%M"),
                et.strftime("%H:%M"), assigned if ctype == "Direct" else "", ctype]
    raise ValueError(ds)


def write_standard_file(path, dataset, rows):
    _, columns = STANDARD_FILES[dataset]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(columns)
        w.writerows(rows)
