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

from . import agent, charts, config, gold, mapping, pipeline, store
from .standard_model import DATASETS, ORDER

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


templates.env.filters.update(money=money, pct=pct, month=month, chart=charts.render)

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
                                "text": ("Sample data loaded: " + result["summary"] + ".") if result["ok"]
                                else "Sample data failed its checks: " + "; ".join(result["errors"])}
    return RedirectResponse("/admin", status_code=303)


# ---------------- client screens ----------------

def client_context(request):
    user = current_user(request)
    if not user:
        return None, None
    return user, current_client(request, user)


@app.get("/", response_class=HTMLResponse)
def overview(request: Request):
    user, client = client_context(request)
    if not user:
        return login_redirect()
    if not client:
        return RedirectResponse("/admin", status_code=303)
    data = gold.overview(client["client_id"]) if gold.has_data(client["client_id"]) else None
    return page(request, "overview.html", user, client, data=data, nav="overview")


@app.get("/health", response_class=HTMLResponse)
def health_page(request: Request):
    user, client = client_context(request)
    if not user:
        return login_redirect()
    if not client:
        return RedirectResponse("/admin", status_code=303)
    cid = client["client_id"]
    checks = gold.health(cid) if gold.has_data(cid) else []
    return page(request, "health.html", user, client, nav="health", checks=checks, built=gold.has_data(cid),
                files=pipeline.files_view(cid))


@app.get("/upload", response_class=HTMLResponse)
def upload_form(request: Request):
    user, client = client_context(request)
    if not user:
        return login_redirect()
    if not client:
        return RedirectResponse("/admin", status_code=303)
    cid = client["client_id"]
    return page(request, "upload.html", user, client, nav="upload",
                datasets=pipeline.dataset_status(cid), files=pipeline.files_view(cid),
                missing=pipeline.missing_minimum(cid), review=len(pipeline.needs_review(cid)),
                can_build=pipeline.ready_to_build(cid),
                results=request.session.pop("upload_results", None), build=request.session.pop("build", None))


def _build_into_session(request, cid):
    b = pipeline.build(cid)
    request.session["build"] = {"ok": b["ok"], "summary": b["summary"], "errors": b["errors"]}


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
        results.append({k: r.get(k) for k in ("file", "ok", "message", "status", "id")})
    request.session["upload_results"] = results
    # Build straight away when everything uploaded was understood.
    if any(r["ok"] for r in results) and pipeline.ready_to_build(cid) and not pipeline.needs_review(cid):
        _build_into_session(request, cid)
    return RedirectResponse("/upload", status_code=303)


@app.post("/build")
def build_now(request: Request):
    user, client = client_context(request)
    if not user or not client:
        return login_redirect()
    _build_into_session(request, client["client_id"])
    return RedirectResponse("/upload", status_code=303)


@app.get("/files/{file_id}", response_class=HTMLResponse)
def review_file(request: Request, file_id: str):
    user, client = client_context(request)
    if not user or not client:
        return login_redirect()
    f = pipeline.get_file(client["client_id"], file_id)
    if not f:
        return RedirectResponse("/upload", status_code=303)
    chosen = request.query_params.get("dataset") or f["dataset"]
    if chosen and chosen not in DATASETS and chosen != "ignore":
        chosen = None
    proposal = f["mapping"] if chosen == f["dataset"] else (
        mapping.map_to_dataset(chosen, f["headers"]) if chosen in DATASETS else {})
    return page(request, "mapping.html", user, client, nav="upload", file=f, chosen=chosen,
                proposal=proposal, datasets=DATASETS, order=ORDER)


@app.post("/files/{file_id}")
async def save_review(request: Request, file_id: str):
    user, client = client_context(request)
    if not user or not client:
        return login_redirect()
    form = await request.form()
    dataset = form.get("dataset") or None
    fields = {k[6:]: v for k, v in form.items() if k.startswith("field:") and v}
    pipeline.set_mapping(client["client_id"], file_id, dataset, fields)
    return RedirectResponse("/upload", status_code=303)


@app.post("/files/{file_id}/remove")
def remove_upload(request: Request, file_id: str):
    user, client = client_context(request)
    if not user or not client:
        return login_redirect()
    pipeline.remove_file(client["client_id"], file_id)
    return RedirectResponse("/upload", status_code=303)


@app.get("/examples/{dataset}")
def download_example(request: Request, dataset: str):
    if not current_user(request):
        return login_redirect()
    if dataset not in DATASETS:
        return PlainTextResponse("Unknown example", status_code=404)
    return PlainTextResponse(pipeline.example_csv(dataset), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="example_{dataset}.csv"'})


@app.get("/ask", response_class=HTMLResponse)
def ask_form(request: Request):
    user, client = client_context(request)
    if not user:
        return login_redirect()
    if not client:
        return RedirectResponse("/admin", status_code=303)
    chats = store.recent_chats(client["client_id"], user["email"])
    for c in chats:
        c["answer"] = json.loads(c["answer_json"])
    return page(request, "ask.html", user, client, nav="ask", chats=chats)


@app.post("/ask")
def ask(request: Request, question: str = Form(...)):
    user, client = client_context(request)
    if not user or not client:
        return login_redirect()
    if question.strip():
        answer = agent.ask(client["client_id"], client["name"], question)
        store.save_chat(client["client_id"], user["email"], question.strip()[:1000], json.dumps(answer))
    return RedirectResponse("/ask", status_code=303)
