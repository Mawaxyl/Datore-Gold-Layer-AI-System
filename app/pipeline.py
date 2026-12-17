"""Uploads and the bronze -> gold build, one client at a time.

Each client has its own folder:
    DATA_ROOT/clients/<client_id>/landing/          bronze: every uploaded file, exactly as it arrived
    DATA_ROOT/clients/<client_id>/files.json        the register: each file, its gold table and its health
    DATA_ROOT/clients/<client_id>/warehouse.duckdb  gold: one clean table per file, plus gold.data_health

Any CSV is accepted. Each file becomes its own gold table in the standard Datore format (see profile.py).
Uploading a file with the same name again replaces the earlier one. The build runs after every upload or
removal, into a new file that is only swapped in when it has finished, so screens never show half a build.
"""

import csv
import io
import json
import os
import re
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

import duckdb

from . import config, profile

BUILD_VERSION = "gold-format-4"          # bump when the gold format changes: older builds are rebuilt on view
RESERVED = {"data_health"}
_locks: dict[str, threading.Lock] = {}


def client_dir(client_id: str) -> Path:
    if not client_id or "/" in client_id or ".." in client_id:
        raise ValueError("bad client id")
    return config.DATA_ROOT / "clients" / client_id


def landing_dir(client_id):
    return client_dir(client_id) / "landing"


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
    (client_dir(client_id) / "files.json").write_text(json.dumps(files, indent=1, default=str))


def datasets(client_id) -> list[dict]:
    """The built gold tables, most recently uploaded first."""
    return sorted([f for f in read_files(client_id) if f.get("table")], key=lambda f: f["uploaded_at"], reverse=True)


def get_dataset(client_id, table):
    return next((f for f in read_files(client_id) if f.get("table") == table), None)


def _read_csv(content: bytes):
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1252", errors="replace")
    sample = text[:20000]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    headers = [h.strip() for h in next(reader, [])]
    rows = [r for r in reader if any(c.strip() for c in r)]
    return headers, rows


def save_upload(client_id: str, filename: str, content: bytes) -> dict:
    """Keeps any CSV exactly as it arrived (bronze). A file with the same name replaces the earlier one."""
    if not filename.lower().endswith(".csv"):
        return {"file": filename, "ok": False, "message": "Only CSV files for now. In Excel: File, Save As, CSV."}
    if len(content) > config.MAX_UPLOAD_BYTES:
        return {"file": filename, "ok": False, "message": "File is over 50 MB."}
    headers, rows = _read_csv(content)
    if not any(headers):
        return {"file": filename, "ok": False, "message": "The file looks empty."}
    file_id = uuid.uuid4().hex[:12]
    landing_dir(client_id).mkdir(parents=True, exist_ok=True)
    (landing_dir(client_id) / f"{file_id}.csv").write_bytes(content)    # never the uploaded name
    files = read_files(client_id)
    replaced = [f for f in files if f["filename"].lower() == filename[:120].lower()]
    for f in replaced:
        (landing_dir(client_id) / f"{f['id']}.csv").unlink(missing_ok=True)
    files = [f for f in files if f not in replaced]
    files.append({"id": file_id, "filename": filename[:120], "uploaded_at": datetime.now(timezone.utc).isoformat(), "rows_in_file": len(rows)})
    _write_files(client_id, files)
    return {"file": filename, "ok": True, "id": file_id, "replaced": bool(replaced),
            "message": ("Replaced the earlier copy. " if replaced else "") + f"{len(rows):,} rows received."}


def set_hidden_columns(client_id, file_id, hidden):
    """The client's choice of columns to leave out of gold for one file. The file is rebuilt at the next build."""
    files = read_files(client_id)
    for f in files:
        if f["id"] == file_id:
            f["hidden_columns"] = sorted(set(hidden))
            f.pop("built_at", None)
    _write_files(client_id, files)


def remove_file(client_id, file_id):
    files = [f for f in read_files(client_id) if f["id"] != file_id]
    (landing_dir(client_id) / f"{file_id}.csv").unlink(missing_ok=True)
    _write_files(client_id, files)


# ---------------- building gold ----------------

def _table_name(filename, taken):
    base = profile.snake(Path(filename).stem)
    name, n = base, 2
    while name in taken or name in RESERVED:
        name, n = f"{base[:56]}_{n}", n + 1
    taken.add(name)
    return name


def _build_one(con, client_id, f, table, workdir):
    """Bronze file -> one gold table in the standard format. Returns the register entry's new fields."""
    headers, rows = _read_csv((landing_dir(client_id) / f"{f['id']}.csv").read_bytes())
    width = len(headers)
    misaligned = sum(1 for r in rows if len(r) != width)
    rows = [(r + [""] * width)[:width] for r in rows]
    cleaned_cols = [[profile.clean(r[i]) for r in rows] for i in range(width)]

    # Personal columns stay in gold and are marked, so the client can see them and decide: any column the
    # client switches off (hidden_columns) is left out of gold. The original file is never changed.
    hidden = set(f.get("hidden_columns") or [])
    columns, withheld, names, choices = [], [], set(), []
    for i, h in enumerate(headers):
        if not h and not any(cleaned_cols[i]):
            continue                                            # an unnamed, empty column: nothing to keep
        personal = profile.is_personal(h, cleaned_cols[i][:50])
        choices.append({"source": h, "personal": personal, "hidden": h in hidden})
        if h in hidden:
            withheld.append(h)
            continue
        name = profile.snake(h or f"column_{i + 1}")
        while name in names:
            name += "_2"
        names.add(name)
        kind = profile.infer_type(h, cleaned_cols[i])
        parse = profile.PARSE[kind]
        values, bad, filled = [], 0, 0
        for v in cleaned_cols[i]:
            if v is None:
                values.append(None)
                continue
            p = parse(v)
            if p is None:
                bad += 1
            else:
                filled += 1
            values.append(p)
        standardised = 0
        if kind == "text" and not profile.ID_LIKE.search(profile.words(h)):
            # one spelling per value: "active", "ACTIVE" and "Active" become the most common form
            counts = {}
            for v in values:
                if v is not None:
                    counts.setdefault(v.lower(), {}).setdefault(v, 0)
                    counts[v.lower()][v] += 1
            best = {k: max(forms, key=forms.get) for k, forms in counts.items() if len(forms) > 1}
            if best:
                for j, v in enumerate(values):
                    if v is not None and v.lower() in best and v != best[v.lower()]:
                        values[j] = best[v.lower()]
                        standardised += 1
        columns.append({"name": name, "source": h, "type": kind, "values": values, "bad": bad, "filled": filled,
                        "standardised": standardised, "personal": personal})

    # exact duplicate rows (after cleaning) are removed
    seen, keep_rows, dups = set(), [], 0
    for r in range(len(rows)):
        key = tuple(c["values"][r] for c in columns)
        if key in seen:
            dups += 1
            continue
        seen.add(key)
        keep_rows.append(r)

    path = Path(workdir) / f"{table}.csv"
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow([c["name"] for c in columns])
        for r in keep_rows:
            w.writerow([profile.to_csv_value(c["type"], c["values"][r]) for c in columns])
    if columns:
        spec = "{" + ", ".join(f"'{c['name']}': '{profile.DUCK[c['type']]}'" for c in columns) + "}"
        con.execute(f"""create table gold."{table}" as select * from read_csv('{path.as_posix()}', header=true,
                        columns={spec}, nullstr='', quote='"', escape='"', delim=',')""")
    else:
        con.execute(f'create table gold."{table}" (no_columns varchar)')

    # profile each column from the loaded table
    n = len(keep_rows)
    for c in columns:
        q = f'"{c["name"]}"'
        distinct, lo, hi = con.execute(f'select count(distinct {q}), min({q}), max({q}) from gold."{table}"').fetchone()
        c["distinct"] = distinct
        if c["type"] in ("integer", "decimal", "money", "percent", "date", "timestamp", "time"):
            c["min"], c["max"] = lo, hi
        if c["type"] in ("text", "boolean") and 0 < distinct <= 15 and not c["personal"] \
                and not profile.ID_LIKE.search(profile.words(c["source"])):
            c["top"] = con.execute(f'select {q}, count(*) from gold."{table}" where {q} is not null '
                                   f'group by 1 order by 2 desc limit 15').fetchall()
        c["filled_in_gold"] = con.execute(f'select count({q}) from gold."{table}"').fetchone()[0]
        del c["values"]

    # data health: how well this table meets the gold standard
    read = len(rows)
    cells = n * len(columns)
    typed_cells = sum(c["filled"] + c["bad"] for c in columns if c["type"] != "text")
    bad_cells = sum(c["bad"] for c in columns)
    empty_cells = sum(n - c["filled_in_gold"] for c in columns)
    checks = [
        ("Rows with the wrong number of columns", misaligned, read),
        ("Duplicate rows removed", dups, read),
        ("Values that did not fit their column's type (left empty)", bad_cells, typed_cells),
        ("Empty values", empty_cells, cells),
    ]
    id_col = next((c for c in columns if profile.ID_LIKE.search(profile.words(c["source"]))
                   and c["type"] in ("text", "integer") and n and c["distinct"] > 0.5 * n), None)
    if id_col:
        repeated = con.execute(f'select coalesce(sum(k - 1), 0) from (select count(*) as k from gold."{table}" '
                               f'where "{id_col["name"]}" is not null group by "{id_col["name"]}" having count(*) > 1)').fetchone()[0]
        checks.append((f"Repeated values in the ID column {id_col['name']}", int(repeated), n))
    health = [{"check": name, "issues": int(i), "total": int(t),
               "health_pct": round(100 * (1 - i / t), 1) if t else 100.0} for name, i, t in checks if t]
    score = round(sum(h["health_pct"] for h in health) / len(health), 1) if health else 100.0
    return {"table": table, "rows": n, "rows_in_file": read, "columns": columns, "withheld": withheld,
            "column_choices": choices, "health": health,
            "health_score": score, "built_at": _now()}


def build(client_id: str, full: bool = False) -> dict:
    """Bronze -> gold. Only new or replaced files are built; tables for unchanged files are kept as they are
    (full=True rebuilds everything). Builds into a copy that replaces the live file only when finished."""
    import shutil
    lock = _locks.setdefault(client_id, threading.Lock())
    with lock:
        cdir = client_dir(client_id)
        cdir.mkdir(parents=True, exist_ok=True)
        files = read_files(client_id)
        tmp = cdir / "warehouse.building.duckdb"
        tmp.unlink(missing_ok=True)
        live, version = warehouse_path(client_id), cdir / "build_version"
        reuse = (not full and live.exists() and version.exists() and version.read_text() == BUILD_VERSION)
        if reuse:
            shutil.copyfile(live, tmp)
        con = duckdb.connect(str(tmp))
        errors = []
        try:
            con.execute("create schema if not exists gold")
            existing = {r[0] for r in con.execute(
                "select table_name from information_schema.tables where table_schema = 'gold'").fetchall()}
            keep = {f["id"] for f in files if reuse and f.get("table") in existing and f.get("built_at")}
            taken = {f["table"] for f in files if f["id"] in keep}
            for t in existing - taken:
                con.execute(f'drop table gold."{t}"')
            with tempfile.TemporaryDirectory() as work:
                for f in sorted(files, key=lambda x: x["uploaded_at"]):
                    if f["id"] in keep:
                        continue
                    for k in ("table", "rows", "columns", "withheld", "column_choices", "health", "health_score",
                              "built_at", "error"):
                        f.pop(k, None)
                    table = _table_name(f["filename"], taken)
                    try:
                        f.update(_build_one(con, client_id, f, table, work))
                    except Exception as e:      # one unreadable file must not stop the others
                        con.execute(f'drop table if exists gold."{table}"')
                        f["error"] = f"Could not be read ({type(e).__name__}): {str(e)[:200]}"
                        errors.append(f"{f['filename']}: {f['error']}")
            con.execute("drop table if exists gold.data_health")
            con.execute("create table gold.data_health (dataset varchar, file_name varchar, check_name varchar, "
                        "issue_count bigint, total_records bigint, health_pct double)")
            rows = [(f["table"], f["filename"], h["check"], h["issues"], h["total"], h["health_pct"])
                    for f in files if f.get("table") for h in f["health"]]
            if rows:
                con.executemany("insert into gold.data_health values (?, ?, ?, ?, ?, ?)", rows)
            con.execute("checkpoint")
        finally:
            con.close()
        os.replace(tmp, live)
        _write_files(client_id, files)
        version.write_text(BUILD_VERSION)
        built = [f for f in files if f.get("table")]
        return {"ok": not errors, "tables": len(built), "rows": sum(f["rows"] for f in built), "errors": errors,
                "rebuilt": len([f for f in files if f["id"] not in keep])}


def ensure_built(client_id):
    """Builds if there are files but no current build (a new deploy, or a build from an older format)."""
    if not read_files(client_id):
        return
    v = client_dir(client_id) / "build_version"
    if not warehouse_path(client_id).exists() or not v.exists() or v.read_text() != BUILD_VERSION:
        build(client_id)


def load_sample_data(client_id: str) -> dict:
    """Fills a demo client with the synthetic Northgate exports, through the normal upload path, and builds it."""
    import sys
    sys.path.insert(0, str(config.REPO_ROOT / "data_gen"))
    import generate  # noqa: E402  (data_gen/generate.py)
    for f in read_files(client_id):
        remove_file(client_id, f["id"])
    with tempfile.TemporaryDirectory() as tmp:
        generate.main(Path(tmp), seed=42)
        for p in sorted(Path(tmp).glob("[!_]*.csv")):
            save_upload(client_id, p.name, p.read_bytes())
    return build(client_id)
