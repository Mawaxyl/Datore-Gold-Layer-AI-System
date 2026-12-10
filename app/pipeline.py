"""Uploads, mapping and the bronze -> silver -> gold build, one client at a time.

Each client has its own folder:
    DATA_ROOT/clients/<client_id>/landing/       every uploaded file, exactly as it arrived (kept)
    DATA_ROOT/clients/<client_id>/files.json     what each file is and how its columns map to the standard model
    DATA_ROOT/clients/<client_id>/raw/           the standard files built from the mapped uploads
    DATA_ROOT/clients/<client_id>/warehouse.duckdb   bronze, silver and gold tables

Any CSV is accepted. Gold builds from whatever datasets are mapped; the MINIMUM ones unlock the contract figures.
"""

import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import config, mapping, normalise
from .standard_model import DATASETS, MINIMUM, ORDER, STANDARD_FILES

SOURCES = ["Time & Attendance (T&A)", "People (HR)", "Finance", "Scheduling"]   # Datore's approved order

EXAMPLES = {   # one example row per standard file, for the optional example downloads
    "clockings": ["7", "JANE SMITH", "HPT-01", "03/11/2026 06:02", "03/11/2026 14:05"],
    "employees": ["EMP0007", "Jane Smith", "Cleaning Operative", "HPT-01", "13.50", "2024-03-21", "Active"],
    "absence": ["EMP0007", "2026-11-18", "2026-11-21", "Sickness"],
    "contracts": ["CON-001", "Harbour Point Estates", "58900", "50200"],
    "sites": ["HPT-01", "Harbour Point Tower", "CON-001"],
    "agency_invoices": ["AG-00001", "HPT-01", "2026-11-02", "16", "376.00"],
    "shifts": ["SH000001", "HPT-01", "2026-11-03", "Early", "06:00", "14:00", "EMP0007", "Direct"],
}

_locks: dict[str, threading.Lock] = {}


def client_dir(client_id: str) -> Path:
    if not client_id or "/" in client_id or ".." in client_id:
        raise ValueError("bad client id")
    return config.DATA_ROOT / "clients" / client_id


def landing_dir(client_id):
    return client_dir(client_id) / "landing"


def raw_dir(client_id):
    return client_dir(client_id) / "raw"


def warehouse_path(client_id):
    return client_dir(client_id) / "warehouse.duckdb"


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------- the file register ----------------

def read_files(client_id) -> list[dict]:
    p = client_dir(client_id) / "files.json"
    return json.loads(p.read_text()) if p.exists() else []


def _write_files(client_id, files):
    client_dir(client_id).mkdir(parents=True, exist_ok=True)
    (client_dir(client_id) / "files.json").write_text(json.dumps(files, indent=1))


def get_file(client_id, file_id):
    return next((f for f in read_files(client_id) if f["id"] == file_id), None)


def _status(f):
    if f["dataset"] == "ignore":
        return "Ignored"
    if not f["dataset"]:
        return "Needs review"
    if mapping.missing_required(f["dataset"], f["mapping"]):
        return "Needs review"
    return f.get("built_status") or "Ready"


def _read_csv(content: bytes):
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("latin-1")
    reader = csv.reader(io.StringIO(text))
    headers = [h.strip() for h in next(reader, [])]
    rows = [r for r in reader if any(c.strip() for c in r)]
    return headers, rows


def save_upload(client_id: str, filename: str, content: bytes) -> dict:
    """Keeps any CSV as it arrived and suggests how it maps onto the standard model."""
    if not filename.lower().endswith(".csv"):
        return {"file": filename, "ok": False, "message": "Only CSV files for now. In Excel: File, Save As, CSV."}
    if len(content) > config.MAX_UPLOAD_BYTES:
        return {"file": filename, "ok": False, "message": "File is over 50 MB."}
    headers, rows = _read_csv(content)
    if not headers or not any(headers):
        return {"file": filename, "ok": False, "message": "The file looks empty."}
    file_id = uuid.uuid4().hex[:12]
    landing_dir(client_id).mkdir(parents=True, exist_ok=True)
    (landing_dir(client_id) / f"{file_id}.csv").write_bytes(content)    # never the uploaded name
    s = mapping.suggest(filename, headers, rows)
    entry = {"id": file_id, "filename": filename[:120], "uploaded_at": _now(), "rows": len(rows),
             "headers": headers, "formats": mapping.describe_columns(headers, rows),
             "dataset": s["dataset"], "mapping": s["mapping"], "method": s["method"], "built_status": None}
    files = read_files(client_id)
    files.append(entry)
    _write_files(client_id, files)
    st = _status(entry)
    label = DATASETS[s["dataset"]]["label"] if s["dataset"] else "not recognised yet"
    if st == "Ready":
        msg = f"Recognised as {label}."
    elif s["dataset"]:
        missing = ", ".join(DATASETS[s["dataset"]]["fields"][f]["label"] for f in s["missing"])
        msg = f"Looks like {label}, but we could not find: {missing}. Review the mapping."
    else:
        msg = "We could not tell what this file is. Review it and choose what it holds."
    return {"file": filename, "ok": True, "id": file_id, "status": st, "message": msg}


def set_mapping(client_id, file_id, dataset, field_map: dict):
    files = read_files(client_id)
    for f in files:
        if f["id"] == file_id:
            if dataset not in DATASETS and dataset != "ignore":
                dataset = None
            f["dataset"] = dataset
            f["mapping"] = {} if dataset in (None, "ignore") else {
                k: v for k, v in field_map.items() if k in DATASETS[dataset]["fields"] and v in f["headers"]}
            f["method"] = "person"
            f["built_status"] = None
    _write_files(client_id, files)


def remove_file(client_id, file_id):
    files = [f for f in read_files(client_id) if f["id"] != file_id]
    (landing_dir(client_id) / f"{file_id}.csv").unlink(missing_ok=True)
    _write_files(client_id, files)


def files_view(client_id):
    out = []
    for f in reversed(read_files(client_id)):
        out.append({**f, "status": _status(f),
                    "dataset_label": DATASETS[f["dataset"]]["label"] if f["dataset"] in DATASETS else
                    ("Ignored" if f["dataset"] == "ignore" else "Not recognised"),
                    "missing_labels": [DATASETS[f["dataset"]]["fields"][m]["label"]
                                       for m in mapping.missing_required(f["dataset"], f["mapping"])]
                    if f["dataset"] in DATASETS else []})
    return out


def dataset_status(client_id):
    """Per standard dataset: is a ready file there, and is it one gold needs."""
    ready = {}
    for f in read_files(client_id):
        if _status(f) not in ("Needs review", "Ignored"):
            ready.setdefault(f["dataset"], []).append(f)
    out = []
    for ds in ORDER:
        spec = DATASETS[ds]
        out.append({"dataset": ds, "label": spec["label"], "source": spec["source"], "unlocks": spec["unlocks"],
                    "required": ds in MINIMUM, "files": len(ready.get(ds, [])), "have": ds in ready})
    return out


def missing_minimum(client_id):
    return [d["label"] for d in dataset_status(client_id) if d["required"] and not d["have"]]


def needs_review(client_id):
    return [f for f in read_files(client_id) if _status(f) == "Needs review"]


def ready_to_build(client_id):
    """Any one mapped dataset is enough to build: gold shows what that data can answer."""
    return any(d["have"] for d in dataset_status(client_id))


# ---------------- building gold ----------------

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


def _write_standard_files(client_id):
    """Applies every ready file's mapping and writes one standard file per dataset (empty if none sent)."""
    rdir = raw_dir(client_id)
    if rdir.exists():
        shutil.rmtree(rdir)
    rdir.mkdir(parents=True)
    report = []
    files = read_files(client_id)
    by_ds = {}
    for f in files:
        if _status(f) not in ("Needs review", "Ignored"):
            by_ds.setdefault(f["dataset"], []).append(f)
    for ds in STANDARD_FILES:
        rows, skipped, total = [], 0, 0
        for f in by_ds.get(ds, []):
            content = (landing_dir(client_id) / f"{f['id']}.csv").read_bytes()
            got, bad = normalise.standard_rows(ds, f["mapping"], content)
            rows += got
            skipped += bad
            total += len(got) + bad
            f["skipped_rows"] = bad
        normalise.write_standard_file(rdir / STANDARD_FILES[ds][0], ds, rows)
        if total:
            src = DATASETS[ds]["source"]
            prev = next((r for r in report if r[0] == src), None)
            if prev:
                prev[2] += skipped
                prev[3] += total
            else:
                report.append([src, "Rows we could not read (bad dates or amounts)", skipped, total])
    with open(rdir / "_load_report.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["source_system", "check_name", "issue_count", "total_records"])
        w.writerows(report)
    _write_files(client_id, files)


def build(client_id: str) -> dict:
    """Maps the uploads to the standard model, then runs bronze -> silver -> gold and every data test.

    Builds into a new file and only swaps it in when every test passes, so screens never
    show half-built or failed data.
    """
    if not ready_to_build(client_id):
        return {"ok": False, "summary": "", "errors": ["Nothing to build yet: upload a file, and check it on Review if it needs it."]}
    lock = _locks.setdefault(client_id, threading.Lock())
    with lock:
        cdir = client_dir(client_id)
        _write_standard_files(client_id)
        tmp = cdir / "warehouse.building.duckdb"
        tmp.unlink(missing_ok=True)
        env = {**os.environ, "DATORE_WAREHOUSE": str(tmp), "DBT_LOG_PATH": str(cdir / "dbt-logs"),
               "DBT_SEND_ANONYMOUS_USAGE_STATS": "false"}
        dbt_vars = json.dumps({"client_id": client_id, "raw_path": str(raw_dir(client_id))})
        cmd = [_dbt_executable(), "--no-use-colors", "build", "--profiles-dir", str(_profiles_dir()), "--vars", dbt_vars,
               "--target-path", str(cdir / "dbt-target")]
        proc = subprocess.run(cmd, cwd=config.DBT_DIR, env=env, capture_output=True, text=True, timeout=600)
        ok = proc.returncode == 0
        tests = re.search(r"PASS=(\d+) WARN=(\d+) ERROR=(\d+).*?TOTAL=(\d+)", proc.stdout)
        summary = ""
        if tests:
            passed, warned, failed, total = (int(x) for x in tests.groups())
            summary = (f"all {total} data checks passed" if ok and not warned
                       else f"{total - warned} of {total} data checks passed, {warned} to look at (unusual margins)"
                       if ok else f"{failed} of {total} checks failed")
        if ok:
            os.replace(tmp, warehouse_path(client_id))
        else:
            tmp.unlink(missing_ok=True)
        files = read_files(client_id)
        for f in files:
            if _status({**f, "built_status": None}) == "Ready":
                bad = f.get("skipped_rows") or 0
                f["built_status"] = ("In your overview" + (f" ({bad:,} unreadable rows skipped)" if bad else "")
                                     if ok else "Failed checks")
        _write_files(client_id, files)
        errors = [re.sub(r"^\S*\d\d:\d\d:\d\d\s+", "", l.strip()) for l in proc.stdout.splitlines()
                  if "ERROR" in l or "FAIL " in l][:8]
        return {"ok": ok, "summary": summary, "errors": errors}


def example_csv(dataset: str) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(STANDARD_FILES[dataset][1])
    w.writerow(EXAMPLES[dataset])
    return out.getvalue()


def load_sample_data(client_id: str) -> dict:
    """Fills a demo client with the synthetic Northgate exports, through the normal upload path, and builds it."""
    sys.path.insert(0, str(config.REPO_ROOT / "data_gen"))
    import generate  # noqa: E402  (data_gen/generate.py)
    for f in read_files(client_id):
        remove_file(client_id, f["id"])
    with tempfile.TemporaryDirectory() as tmp:
        generate.main(Path(tmp), seed=42)
        for p in sorted(Path(tmp).glob("[!_]*.csv")):
            save_upload(client_id, p.name, p.read_bytes())
    return build(client_id)
