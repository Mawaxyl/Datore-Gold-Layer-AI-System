"""The Datore gold demo web app.

Run locally:   uvicorn app.main:app --reload
On Azure:      gunicorn -k uvicorn.workers.UvicornWorker app.main:app   (see README)
"""

import json
from pathlib import Path

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from . import agent, charts, config, dashboards, gold, pipeline, store

HERE = Path(__file__).resolve().parent
app = FastAPI(title="Datore gold demo", docs_url=None, redoc_url=None)
app.add_middleware(SessionMiddleware, secret_key=config.SECRET_KEY, same_site="lax",
                   https_only=config.IS_PRODUCTION, max_age=8 * 3600)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")


def money(v):
    return "" if v is None else f"£{v:,.0f}"


def pct(v):
    return "" if v is None else f"{v:.1f}%"


def month(d):
    return d.strftime("%b %Y") if d else ""


def isodate(s):
    try:
        from datetime import date
        return date.fromisoformat(str(s)[:10]).strftime("%d %b %Y")
    except ValueError:
        return s


def answer_html(text):
    """The AI's answer as safe HTML: escaped, **bold** kept as bold, line breaks kept, nothing else."""
    import re
    from markupsafe import Markup, escape
    s = str(escape(text or ""))
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?m)^#{1,6}\s*", "", s)
    s = re.sub(r"(?m)^\s*[-*]\s+", "• ", s)
    return Markup(s.replace("\n", "<br>"))


templates.env.filters.update(money=money, pct=pct, month=month, isodate=isodate, chart=charts.render,
                             answer=answer_html)

store.init()


# ---------------- who is signed in, and which client they are looking at ----------------

def current_user(request: Request):
    email = request.session.get("email")
    return store.get_user(email) if email else None


def current_client(request: Request, user):
    """Client users only ever see their own client. Admins pick one to view."""
    if not user:
        return None
    client_id = user["client_id"] if user["role"] == "client" else request.session.get("viewing")
    return store.get_client(client_id) if client_id else None


def page(request, name, user, client=None, **ctx):
    return templates.TemplateResponse(request, name, {"user": user, "client": client,
                                                      "ai_mode": config.AI_PROVIDER, **ctx})


def login_redirect():
    return RedirectResponse("/login", status_code=303)


@app.get("/healthz")
def healthz():
    return {"ok": True}


# ---------------- sign in ----------------

@app.get("/login", response_class=HTMLResponse)
def login_form(request: Request):
    return page(request, "login.html", None)


@app.post("/login")
def login(request: Request, email: str = Form(...), password: str = Form(...)):
    user = store.authenticate(email, password)
    if not user:
        return page(request, "login.html", None, error="That email and password don't match.", email=email)
    request.session.clear()
    request.session["email"] = user["email"]
    return RedirectResponse("/admin" if user["role"] == "admin" else "/", status_code=303)


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return login_redirect()


# ---------------- Datore admin: clients and users ----------------

def require_admin(request):
    user = current_user(request)
    return user if user and user["role"] == "admin" else None


@app.get("/admin", response_class=HTMLResponse)
def admin(request: Request):
    user = require_admin(request)
    if not user:
        return login_redirect()
    return page(request, "admin.html", user, current_client(request, user),
                clients=store.list_clients(), users=store.list_users(),
                flash=request.session.pop("flash", None))


@app.post("/admin/clients")
def admin_create_client(request: Request, name: str = Form(...), demo: str = Form("")):
    if not require_admin(request):
        return login_redirect()
    try:
        client_id = store.create_client(name, is_demo=bool(demo))
        request.session["viewing"] = client_id
        request.session["flash"] = {"tone": "success", "text": f"Client \"{name.strip()}\" created."}
    except ValueError as e:
        request.session["flash"] = {"tone": "error", "text": str(e)}
    return RedirectResponse("/admin", status_code=303)


@app.post("/admin/users")
def admin_add_user(request: Request, client_id: str = Form(...), email: str = Form(...), name: str = Form("")):
    if not require_admin(request):
        return login_redirect()
    try:
        temp = store.add_client_user(client_id, email, name)
        request.session["flash"] = {"tone": "success",
                                    "text": f"User {email.strip().lower()} added. One-time password: {temp} "
                                            f"(share it privately; it is not shown again)."}
    except ValueError as e:
        request.session["flash"] = {"tone": "error", "text": str(e)}
    return RedirectResponse("/admin", status_code=303)


@app.post("/admin/clients/{client_id}/delete")
def admin_delete_client(request: Request, client_id: str):
    """Deletes a client for good: its users, questions, dashboards, uploaded files and gold tables."""
    import shutil
    if not require_admin(request):
        return login_redirect()
    client = store.get_client(client_id)
    if not client:
        return RedirectResponse("/admin", status_code=303)
    users = store.delete_client(client_id)
    folder = pipeline.client_dir(client_id)
    if folder.exists():
        shutil.rmtree(folder)
    if request.session.get("viewing") == client_id:
        request.session.pop("viewing", None)
    request.session["flash"] = {"tone": "success", "text": f"Client \"{client['name']}\" deleted, with "
                                f"{users} user{'s' if users != 1 else ''}, their questions, dashboards and data."}
    return RedirectResponse("/admin", status_code=303)


@app.post("/admin/view")
def admin_view(request: Request, client_id: str = Form(...)):
    if not require_admin(request):
        return login_redirect()
    if store.get_client(client_id):
        request.session["viewing"] = client_id
    return RedirectResponse("/", status_code=303)


@app.post("/admin/sample")
def admin_sample(request: Request, client_id: str = Form(...)):
    if not require_admin(request):
        return login_redirect()
    client = store.get_client(client_id)
    if not client or not client["is_demo"]:
        request.session["flash"] = {"tone": "error",
                                    "text": "Sample data can only be loaded into a demo client, never a real one."}
        return RedirectResponse("/admin", status_code=303)
    result = pipeline.load_sample_data(client_id)
    request.session["viewing"] = client_id
    request.session["flash"] = {"tone": "success" if result["ok"] else "error",
                                "text": (f"Sample data loaded: {result['tables']} tables, {result['rows']:,} rows in gold.") if result["ok"]
                                else "Some sample files could not be read: " + "; ".join(result["errors"])}
    return RedirectResponse("/admin", status_code=303)


# ---------------- client screens ----------------

def client_context(request):
    user = current_user(request)
    if not user:
        return None, None
    return user, current_client(request, user)


def _client_or_redirect(request):
    user, client = client_context(request)
    if not user:
        return None, None, login_redirect()
    if not client:
        return None, None, RedirectResponse("/admin", status_code=303)
    pipeline.ensure_built(client["client_id"])
    return user, client, None


@app.get("/", response_class=HTMLResponse)
def overview(request: Request):
    user, client, redirect = _client_or_redirect(request)
    if redirect:
        return redirect
    return page(request, "overview.html", user, client, data=gold.summary(client["client_id"]), nav="overview")


@app.get("/datasets/{table}", response_class=HTMLResponse)
def dataset_page(request: Request, table: str):
    user, client, redirect = _client_or_redirect(request)
    if redirect:
        return redirect
    d = pipeline.get_dataset(client["client_id"], table)
    if not d:
        return RedirectResponse("/", status_code=303)
    cols, rows = gold.preview(client["client_id"], table)
    return page(request, "dataset.html", user, client, nav="overview", d=d, preview_cols=cols,
                preview_rows=[[gold.fmt(v) for v in r] for r in rows])


@app.post("/datasets/{table}/columns")
async def dataset_columns(request: Request, table: str):
    """Saves which columns this client wants in gold, then rebuilds just that table."""
    user, client = client_context(request)
    if not user or not client:
        return login_redirect()
    cid = client["client_id"]
    d = pipeline.get_dataset(cid, table)
    if not d:
        return RedirectResponse("/", status_code=303)
    keep = set((await request.form()).getlist("keep"))
    sources = [ch["source"] for ch in d.get("column_choices") or []]
    pipeline.set_hidden_columns(cid, d["id"], [s for s in sources if s not in keep])
    pipeline.build(cid)
    return RedirectResponse(f"/datasets/{table}", status_code=303)


@app.get("/health", response_class=HTMLResponse)
def health_page(request: Request):
    user, client, redirect = _client_or_redirect(request)
    if redirect:
        return redirect
    cid = client["client_id"]
    return page(request, "health.html", user, client, nav="health", data=gold.summary(cid),
                files=pipeline.read_files(cid))


@app.get("/upload", response_class=HTMLResponse)
def upload_form(request: Request):
    user, client, redirect = _client_or_redirect(request)
    if redirect:
        return redirect
    cid = client["client_id"]
    files = sorted(pipeline.read_files(cid), key=lambda f: f["uploaded_at"], reverse=True)
    return page(request, "upload.html", user, client, nav="upload", files=files,
                results=request.session.pop("upload_results", None), build=request.session.pop("build", None))


def _build_into_session(request, cid):
    b = pipeline.build(cid)
    request.session["build"] = b


@app.post("/upload")
async def upload(request: Request, files: list[UploadFile] = File(...)):
    user, client = client_context(request)
    if not user or not client:
        return login_redirect()
    cid = client["client_id"]
    results = []
    for f in files[:10]:
        content = await f.read(config.MAX_UPLOAD_BYTES + 1)
        r = pipeline.save_upload(cid, f.filename or "file", content)
        results.append({k: r.get(k) for k in ("file", "ok", "message")})
    request.session["upload_results"] = results
    if any(r["ok"] for r in results):
        _build_into_session(request, cid)
    return RedirectResponse("/upload", status_code=303)


@app.post("/build")
def build_now(request: Request):
    user, client = client_context(request)
    if not user or not client:
        return login_redirect()
    request.session["build"] = pipeline.build(client["client_id"], full=True)
    return RedirectResponse("/upload", status_code=303)


@app.post("/files/{file_id}/remove")
def remove_upload(request: Request, file_id: str):
    user, client = client_context(request)
    if not user or not client:
        return login_redirect()
    pipeline.remove_file(client["client_id"], file_id)
    _build_into_session(request, client["client_id"])
    return RedirectResponse("/upload", status_code=303)


@app.get("/ask", response_class=HTMLResponse)
def ask_form(request: Request):
    user, client, redirect = _client_or_redirect(request)
    if redirect:
        return redirect
    cid = client["client_id"]
    chats = store.recent_chats(cid, user["email"])
    for c in chats:
        c["answer"] = json.loads(c["answer_json"])
    datasets = pipeline.datasets(cid)
    focus = request.query_params.get("focus", request.session.get("ask_focus", ""))
    if not any(d["table"] == focus for d in datasets):
        focus = ""
    chips = ["What data have I uploaded?", "What did the last upload fix?"]
    first = next((d for d in datasets if d["table"] == focus), datasets[0] if datasets else None)
    if first:
        status = next((c for c in first["columns"] if agent.STATUS_WORDS.search(c["name"]) and c.get("top")), None)
        if status:
            chips.insert(0, f"How many records are there by {status['name'].replace('_', ' ')}?")
        chips.insert(0, f"Summarise {first['filename']}")
    chips.insert(1, f"Build a dashboard of {first['filename']}") if first else None
    return page(request, "ask.html", user, client, nav="ask", chats=chats, datasets=datasets, chips=chips,
                boards=store.list_dashboards(cid), flash=request.session.pop("flash", None),
                focus=focus, focus_d=next((d for d in datasets if d["table"] == focus), None))


@app.post("/ask/clear")
def clear_chats(request: Request, chat_id: str = Form("")):
    user, client = client_context(request)
    if not user or not client:
        return login_redirect()
    store.delete_chats(client["client_id"], user["email"], int(chat_id) if chat_id.isdigit() else None)
    return RedirectResponse("/ask", status_code=303)


@app.post("/ask")
def ask(request: Request, question: str = Form(...), focus: str = Form("")):
    user, client = client_context(request)
    if not user or not client:
        return login_redirect()
    request.session["ask_focus"] = focus
    if question.strip():
        answer = agent.ask(client["client_id"], client["name"], question, focus, user["email"])
        store.save_chat(client["client_id"], user["email"], question.strip()[:1000], json.dumps(answer, default=str))
    return RedirectResponse("/ask", status_code=303)


# ---------------- dashboards ----------------

@app.get("/dashboards", response_class=HTMLResponse)
def dashboards_list(request: Request):
    user, client, redirect = _client_or_redirect(request)
    if redirect:
        return redirect
    return page(request, "dashboards.html", user, client, nav="dashboards",
                boards=store.list_dashboards(client["client_id"]), has_data=gold.has_data(client["client_id"]))


@app.get("/dashboards/{dashboard_id}", response_class=HTMLResponse)
def dashboard_page(request: Request, dashboard_id: int):
    user, client, redirect = _client_or_redirect(request)
    if redirect:
        return redirect
    cid = client["client_id"]
    board = store.get_dashboard(cid, dashboard_id)
    if not board:
        return RedirectResponse("/dashboards", status_code=303)
    tiles = dashboards.view(cid, board["tiles"]) if gold.has_data(cid) else []
    return page(request, "dashboard.html", user, client, nav="dashboards", board=board, tiles=tiles,
                kpis=[t for t in tiles if t["kind"] == "kpi"], others=[t for t in tiles if t["kind"] != "kpi"])


def _board_or_none(request, dashboard_id):
    user, client = client_context(request)
    if not user or not client:
        return None, None
    return client, store.get_dashboard(client["client_id"], dashboard_id)


@app.post("/dashboards/{dashboard_id}/rename")
def dashboard_rename(request: Request, dashboard_id: int, title: str = Form(...)):
    client, board = _board_or_none(request, dashboard_id)
    if board:
        store.save_dashboard(client["client_id"], dashboard_id, title=title)
    return RedirectResponse(f"/dashboards/{dashboard_id}", status_code=303)


@app.post("/dashboards/{dashboard_id}/delete")
def dashboard_delete(request: Request, dashboard_id: int):
    client, board = _board_or_none(request, dashboard_id)
    if board:
        store.delete_dashboard(client["client_id"], dashboard_id)
    return RedirectResponse("/dashboards", status_code=303)


@app.post("/dashboards/{dashboard_id}/tiles/{i}/{action}")
def dashboard_tile(request: Request, dashboard_id: int, i: int, action: str):
    client, board = _board_or_none(request, dashboard_id)
    if board and 0 <= i < len(board["tiles"]):
        tiles = board["tiles"]
        if action == "remove":
            tiles.pop(i)
        elif action == "up" and i > 0:
            tiles[i - 1], tiles[i] = tiles[i], tiles[i - 1]
        elif action == "down" and i < len(tiles) - 1:
            tiles[i + 1], tiles[i] = tiles[i], tiles[i + 1]
        store.save_dashboard(client["client_id"], dashboard_id, tiles=tiles)
    return RedirectResponse(f"/dashboards/{dashboard_id}", status_code=303)


@app.post("/dashboards/pin")
def dashboard_pin(request: Request, chat_id: int = Form(...), chart_index: int = Form(...),
                  dashboard_id: str = Form(""), new_title: str = Form("")):
    """Pins a chart from an answer to a dashboard (an existing one, or a new one)."""
    user, client = client_context(request)
    if not user or not client:
        return login_redirect()
    cid = client["client_id"]
    chat = store.get_chat(cid, user["email"], chat_id)
    charts_ = (json.loads(chat["answer_json"]).get("charts") or []) if chat else []
    if not (0 <= chart_index < len(charts_)) or not (charts_[chart_index].get("source") or {}).get("sql"):
        request.session["flash"] = {"tone": "error", "text": "That chart can't be pinned (it has no saved query)."}
        return RedirectResponse("/ask", status_code=303)
    ch = charts_[chart_index]
    spec = {"kind": "chart", "title": ch["title"] or "Chart", **ch["source"]}
    try:
        tile = dashboards.make_tile(cid, spec)
    except ValueError as e:
        request.session["flash"] = {"tone": "error", "text": f"Not pinned: {e}"}
        return RedirectResponse("/ask", status_code=303)
    board = store.get_dashboard(cid, int(dashboard_id)) if dashboard_id.isdigit() else None
    if board:
        if len(board["tiles"]) >= dashboards.MAX_TILES:
            request.session["flash"] = {"tone": "error", "text": f"{board['title']} already has "
                                        f"{dashboards.MAX_TILES} tiles. Remove one first, or pin to a new dashboard."}
            return RedirectResponse("/ask", status_code=303)
        store.save_dashboard(cid, board["id"], tiles=board["tiles"] + [tile])
        target = board["id"]
    else:
        target = store.create_dashboard(cid, new_title or "My dashboard", [tile], user["email"])
    return RedirectResponse(f"/dashboards/{target}", status_code=303)
