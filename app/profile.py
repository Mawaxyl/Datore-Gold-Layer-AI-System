"""The Datore gold format: how any uploaded table is cleaned into the same standard shape.

The standard is about FORMAT, not business meaning. Every gold table, whatever it holds, has:
  - column names in lower snake_case (Full Name -> full_name), unique within the table
  - one type per column, worked out from the values: date, timestamp, time, integer, decimal,
    money (£), percent, yes/no, or text. IDs and codes stay text, so "007" keeps its zeros
  - values trimmed; blanks and placeholders ("", "n/a", "null", "-") as empty
  - UK dates read day first (03/11/2026 is 3 November); £ signs, commas and (brackets) handled
  - exact duplicate rows removed
  - columns that identify a person (names, emails, phones, addresses, dates of birth...) marked personal;
    they stay unless the client switches them off (pipeline: hidden_columns)
A value that does not fit its column's type is left empty and counted in data health, never guessed.
"""

import re
from datetime import date, datetime, time

EMPTY = {"", "null", "none", "n/a", "na", "-", "--", "nan", "#n/a", "nil", "(blank)"}
TRUE = {"true", "yes", "y"}
FALSE = {"false", "no", "n"}
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}

PERSONAL = re.compile(
    r"^(name|names)$|\b(first|last|sur|fore|full|given|middle|display|employee|staff|user|person|worker|preferred|maiden)\s?names?\b"
    r"|\b(surname|forename|e ?mail|phone|mobile|telephone|tel|address|postcode|post code|zip|dob|birth|ni number|"
    r"national insurance|nino|bank|sort code|account number|iban|passport|password|ethnicity|religion|gender|sex|"
    r"medical|disability|next of kin|emergency contact)\b")
ID_LIKE = re.compile(r"(^|\s)(id|ref|reference|code|no|number|num|key|uuid|guid|payroll|badge)$|^(id|ref|code)\b")

# DuckDB type for each gold type
DUCK = {"text": "varchar", "integer": "bigint", "decimal": "double", "money": "decimal(18,2)",
        "percent": "double", "boolean": "boolean", "date": "date", "timestamp": "timestamp", "time": "time"}


def words(header: str) -> str:
    h = re.sub(r"([a-z])([A-Z])", r"\1 \2", str(header))          # FullName -> Full Name
    return " ".join(re.sub(r"[^a-z0-9]+", " ", h.lower()).split())


def snake(header: str) -> str:
    s = words(header).replace(" ", "_") or "column"
    return "c_" + s if s[0].isdigit() else s[:60]


def is_personal(header: str, values=()) -> bool:
    """Columns that identify or describe a person: marked Personal in gold, and the client can switch them off."""
    if PERSONAL.search(words(header)):
        return True
    v = [x for x in values if x][:50]
    return bool(v) and sum("@" in x and "." in x.split("@")[-1] for x in v) >= 0.8 * len(v)


# ---------- parsing single values ----------

def _int(v):
    if re.fullmatch(r"-?\d{1,3}(,\d{3})+|-?\d{1,18}", v):
        return int(v.replace(",", ""))
    return None


def _dec(v):
    neg = v.startswith("(") and v.endswith(")")
    w = v.strip("()").replace(",", "").replace(" ", "")
    if re.fullmatch(r"-?\d*\.?\d+", w):
        n = float(w)
        return -n if neg else n
    return None


def _money(v):
    w = v.replace("£", "").replace("GBP", "").replace("gbp", "").strip()
    return _dec(w)


def _pct(v):
    return _dec(v[:-1].strip()) if v.endswith("%") else None


def _date(v):
    v = v.strip()
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", v)
    if m:
        y, mo, d = map(int, m.groups())
    else:
        m = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{2}|\d{4})", v)
        if m:
            d, mo, y = map(int, m.groups())
            y += 2000 if y < 100 else 0
        else:
            m = re.fullmatch(r"(\d{1,2})[ -]([A-Za-z]{3,9})[ -,]*(\d{2}|\d{4})", v)
            if not m or m.group(2)[:3].lower() not in MONTHS:
                return None
            d, mo, y = int(m.group(1)), MONTHS[m.group(2)[:3].lower()], int(m.group(3))
            y += 2000 if y < 100 else 0
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def _time(v):
    m = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?(?:\.\d+)?", v.strip())
    if not m:
        return None
    h, mi, s = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
    return time(h, mi, s) if h < 24 and mi < 60 and s < 60 else None


def _timestamp(v):
    m = re.fullmatch(r"(.+?)[ T](\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?)(?:Z|[+-]\d{2}:?\d{2})?", v.strip())
    if not m:
        return None
    d, t = _date(m.group(1)), _time(m.group(2))
    return datetime.combine(d, t) if d and t else None


def _yyyymm(v):
    """202604 -> 1 April 2026; 20260415 -> 15 April 2026 (period and date numbers from finance systems)."""
    m = re.fullmatch(r"((?:19|20)\d{2})(0[1-9]|1[0-2])(\d{2})?", v.strip())
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3) or 1))
    except ValueError:
        return None


def _bool(v):
    w = v.lower()
    return True if w in TRUE else False if w in FALSE else None


PARSERS = [("boolean", _bool), ("integer", _int), ("decimal", _dec), ("money", _money), ("percent", _pct),
           ("date", _date), ("timestamp", _timestamp), ("time", _time)]
PARSE = dict(PARSERS) | {"text": lambda v: v, "date": lambda v: _date(v) or _yyyymm(v)}


def clean(v):
    v = (v or "").strip()
    return None if v.lower() in EMPTY else re.sub(r"\s+", " ", v)


def infer_type(header: str, values: list) -> str:
    """The type at least 80% of the filled values fit. IDs and codes always stay text."""
    vals = [v for v in values if v is not None][:3000]
    if not vals:
        return "text"
    w = words(header)
    # a column of period numbers (202604) or date numbers (20260415) is a date, not a count or an ID
    if all(re.fullmatch(r"\d{6}|\d{8}", v) for v in vals) and all(_yyyymm(v) for v in vals[:500]) and \
            (re.search(r"date|month|period|yyyy|year|ym\b", w) or len(set(vals)) < 0.5 * len(vals)):
        return "date"
    if ID_LIKE.search(w) or any(re.fullmatch(r"0\d+", v) for v in vals[:500]):     # codes, or numbers with leading zeros
        return "text"
    need = 0.8 * len(vals)
    has_pound = sum("£" in v for v in vals) >= 0.5 * len(vals)
    for name, fn in PARSERS:
        if name == "boolean" and len({v.lower() for v in vals}) > 2:
            continue
        if name == "decimal" and has_pound:
            continue
        if sum(fn(v) is not None for v in vals) >= need:
            return name
    return "text"


def to_csv_value(kind: str, parsed):
    """How a parsed value is written to the clean file DuckDB loads."""
    if parsed is None:
        return ""
    if kind in ("date", "time"):
        return parsed.isoformat()
    if kind == "timestamp":
        return parsed.isoformat(sep=" ")
    if kind == "boolean":
        return "true" if parsed else "false"
    if kind == "money":
        return f"{parsed:.2f}"
    return str(parsed)
