"""Uploads and the bronze -> silver -> gold run, one client at a time.

Each client gets its own folder:
    DATA_ROOT/clients/<client_id>/raw/            the uploaded exports (bronze input)
    DATA_ROOT/clients/<client_id>/warehouse.duckdb  bronze, silver and gold tables
"""

import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

from . import config

# Each export we accept: the file name the pipeline expects, the system it comes from,
# and a column that only that export has (how we recognise a file whatever it is called).
EXPORTS = {
    "ta_clockings.csv": {
        "source": "T&A", "marker": "payroll no",
        "columns": ["Payroll No", "Employee Name", "Site", "Clock In", "Clock Out"],
        "example": ["7", "JANE SMITH", "HPT-01", "03/11/2026 06:02", "03/11/2026 14:05"],
        "notes": "One row per clocking. Payroll No is the number in the HR employee ID (EMP0007 -> 7). "
                 "Dates as dd/mm/yyyy HH:MM. Clock Out may be blank (8 hours is assumed and flagged).",
    },
    "hr_employees.csv": {
        "source": "People (HR)", "marker": "job_title",
        "columns": ["employee_id", "full_name", "job_title", "base_site", "hourly_rate", "start_date", "status"],
        "example": ["EMP0007", "Jane Smith", "Cleaning Operative", "HPT-01", "13.50", "2024-03-21", "Active"],
        "notes": "One row per person. employee_id as EMP plus a number. hourly_rate in pounds (a £ sign is fine). "
                 "Dates as yyyy-mm-dd.",
    },
    "hr_absence.csv": {
        "source": "People (HR)", "marker": "absence_start",
        "columns": ["employee_id", "absence_start", "absence_end", "reason"],
        "example": ["EMP0007", "2026-11-18", "2026-11-21", "Sickness"],
        "notes": "One row per absence spell, first and last day included. Dates as yyyy-mm-dd.",
    },
    "sched_shifts.csv": {
        "source": "Scheduling", "marker": "shift_id",
        "columns": ["shift_id", "site_code", "shift_date", "shift_name", "start_time", "end_time",
                    "assigned_employee_id", "cover_type"],
        "example": ["SH000001", "HPT-01", "2026-11-03", "Early", "06:00", "14:00", "EMP0007", "Direct"],
        "notes": "One row per scheduled shift. cover_type is Direct, Agency or Unfilled. "
                 "assigned_employee_id is blank for Agency and Unfilled.",
    },
    "fin_contracts.csv": {
        "source": "Finance", "marker": "monthly_value_gbp",
        "columns": ["contract_id", "client_name", "monthly_value_gbp", "monthly_labour_budget_gbp"],
        "example": ["CON-001", "Harbour Point Estates", "58900", "50200"],
        "notes": "One row per contract. client_name is your end client. Values are monthly, in pounds.",
    },
    "fin_sites.csv": {
        "source": "Finance", "marker": "site_name",
        "columns": ["site_code", "site_name", "contract_id"],
        "example": ["HPT-01", "Harbour Point Tower", "CON-001"],
        "notes": "One row per site, linking it to its contract. Site codes must match T&A and Scheduling.",
    },
    "fin_agency_invoices.csv": {
        "source": "Finance", "marker": "invoice_no",
        "columns": ["invoice_no", "site_code", "week_commencing", "hours", "amount_gbp"],
        "example": ["AG-00001", "HPT-01", "2026-11-02", "16", "376.00"],
        "notes": "One row per agency invoice line, per site per week. Dates as yyyy-mm-dd.",
    },
}
SOURCES = ["T&A", "People (HR)", "Finance", "Scheduling"]   # Datore's approved order

_locks: dict[str, threading.Lock] = {}


def client_dir(client_id: str) -> Path:
    if not client_id or "/" in client_id or ".." in client_id:
        raise ValueError("bad client id")
    return config.DATA_ROOT / "clients" / client_id


def raw_dir(client_id):
    return client_dir(client_id) / "raw"


def warehouse_path(client_id):
    return client_dir(client_id) / "warehouse.duckdb"


def _log_path(client_id):
    return client_dir(client_id) / "uploads.json"


def read_log(client_id):
    p = _log_path(client_id)
    return json.loads(p.read_text()) if p.exists() else []


def _write_log(client_id, entries):
    _log_path(client_id).write_text(json.dumps(entries[-50:], indent=1))


def _header(content: bytes):
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("latin-1")
    return [h.strip() for h in next(csv.reader(io.StringIO(text)), [])]


def detect_export(content: bytes):
    """Works out which export a CSV is from its header row. Returns the expected file name or None."""
    cols = {h.lower() for h in _header(content)}
    for name, spec in EXPORTS.items():
        if spec["marker"] in cols:
            return name
    return None


def missing_columns(export: str, content: bytes):
    have = {h.lower() for h in _header(content)}
    return [c for c in EXPORTS[export]["columns"] if c.lower() not in have]


def template_csv(export: str) -> str:
    spec = EXPORTS[export]
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(spec["columns"])
    w.writerow(spec["example"])
    return out.getvalue()


def save_upload(client_id: str, filename: str, content: bytes) -> dict:
    if not filename.lower().endswith(".csv"):
        return {"file": filename, "ok": False, "message": "Only CSV files for now."}
    if len(content) > config.MAX_UPLOAD_BYTES:
        return {"file": filename, "ok": False, "message": "File is over 50 MB."}
    export = detect_export(content)
    if not export:
        return {"file": filename, "ok": False,
                "message": "We could not tell which system this file came from. Use one of the templates below."}
    missing = missing_columns(export, content)
    if missing:
        return {"file": filename, "ok": False,
                "message": f"Looks like {EXPORTS[export]['source']} ({export}) but is missing columns: "
                           + ", ".join(missing) + ". Check it against the template."}
    rows = max(content.count(b"\n") - 1, 0)
    raw_dir(client_id).mkdir(parents=True, exist_ok=True)
    # Never trust the uploaded name: the file is saved under the name the pipeline expects.
    (raw_dir(client_id) / export).write_bytes(content)
    entry = {"file": filename, "export": export, "source": EXPORTS[export]["source"], "rows": rows,
             "uploaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "status": "Received"}
    log = read_log(client_id)
    log.append(entry)
    _write_log(client_id, log)
    return {**entry, "ok": True, "message": f"Recognised as {EXPORTS[export]['source']} ({export})"}


def source_status(client_id: str):
    """For each system: which of its exports we have, and when they arrived."""
    have = {p.name: p.stat().st_mtime for p in raw_dir(client_id).glob("*.csv")} if raw_dir(client_id).exists() else {}
    out = []
    for source in SOURCES:
        files = [f for f, s in EXPORTS.items() if s["source"] == source]
        got = [f for f in files if f in have]
        latest = max((have[f] for f in got), default=None)
        out.append({
            "source": source,
            "exports": [{"name": f, "columns": EXPORTS[f]["columns"], "notes": EXPORTS[f]["notes"],
                         "have": f in have} for f in files],
            "files": files,
            "missing": [f for f in files if f not in have],
            "complete": len(got) == len(files),
            "updated": datetime.fromtimestamp(latest, timezone.utc).strftime("%d %b %Y") if latest else None,
        })
    return out


def ready_to_build(client_id):
    return all(s["complete"] for s in source_status(client_id))


def _dbt_executable():
    candidate = Path(sys.executable).parent / ("dbt.exe" if os.name == "nt" else "dbt")
    return str(candidate) if candidate.exists() else (shutil.which("dbt") or "dbt")


def _profiles_dir() -> Path:
    """dbt writes small files next to profiles.yml, and the app's code folder may be read-only
    on Azure, so a copy of the profile lives in the data folder."""
    d = config.DATA_ROOT / "dbt-profiles"
    d.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(config.DBT_DIR / "profiles.yml", d / "profiles.yml")
    return d


def build(client_id: str) -> dict:
    """Runs bronze -> silver -> gold and the data tests for one client.

    Builds into a new file and only swaps it in when every test passes, so screens never
    show half-built or failed data.
    """
    lock = _locks.setdefault(client_id, threading.Lock())
    with lock:
        cdir = client_dir(client_id)
        tmp = cdir / "warehouse.building.duckdb"
        tmp.unlink(missing_ok=True)
        env = {**os.environ, "DATORE_WAREHOUSE": str(tmp), "DBT_LOG_PATH": str(cdir / "dbt-logs"),
               "DBT_SEND_ANONYMOUS_USAGE_STATS": "false"}
        dbt_vars = json.dumps({"client_id": client_id, "raw_path": str(raw_dir(client_id))})
        cmd = [_dbt_executable(), "--no-use-colors", "build", "--profiles-dir", str(_profiles_dir()), "--vars", dbt_vars,
               "--target-path", str(cdir / "dbt-target")]
        proc = subprocess.run(cmd, cwd=config.DBT_DIR, env=env, capture_output=True, text=True, timeout=600)
        ok = proc.returncode == 0
        tests = re.search(r"PASS=(\d+).*?ERROR=(\d+).*?TOTAL=(\d+)", proc.stdout)
        summary = (f"all {tests.group(3)} data checks passed" if ok and tests
                   else f"{tests.group(2)} of {tests.group(3)} checks failed" if tests else "")
        if ok:
            os.replace(tmp, warehouse_path(client_id))
        else:
            tmp.unlink(missing_ok=True)
        log = read_log(client_id)
        for e in log:
            if e.get("status") == "Received":
                e["status"] = "In your overview" if ok else "Failed checks"
        _write_log(client_id, log)
        errors = [re.sub(r"^\S*\d\d:\d\d:\d\d\s+", "", l.strip()) for l in proc.stdout.splitlines()
                  if "ERROR" in l or "FAIL " in l][:8]
        return {"ok": ok, "summary": summary, "errors": errors}


def load_sample_data(client_id: str) -> dict:
    """Fills a client with the synthetic Northgate exports and builds it. For demos only."""
    sys.path.insert(0, str(config.REPO_ROOT / "data_gen"))
    import generate  # noqa: E402  (data_gen/generate.py)
    generate.main(raw_dir(client_id), seed=42)
    log = read_log(client_id)
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for name, spec in EXPORTS.items():
        rows = max(sum(1 for _ in open(raw_dir(client_id) / name, encoding="utf-8")) - 1, 0)
        log.append({"file": name, "export": name, "source": spec["source"], "rows": rows,
                    "uploaded_at": stamp, "status": "Received"})
    _write_log(client_id, log)
    return build(client_id)
