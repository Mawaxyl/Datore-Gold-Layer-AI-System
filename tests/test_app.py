"""End-to-end checks of the web app with the demo AI (no AI service needed)."""

import re
from datetime import date, datetime

from fastapi.testclient import TestClient


def login(c, email, password):
    return c.post("/login", data={"email": email, "password": password}, follow_redirects=False)


def new_client_user(client, name, email):
    """Admin creates a real (non-demo) client and one user; returns a signed-in TestClient for that user."""
    admin = TestClient(client.app)
    login(admin, "admin@test.local", "admin-pass-123")
    admin.post("/admin/clients", data={"name": name})
    cid = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    page = admin.post("/admin/users", data={"client_id": cid, "email": email}).text
    pw = re.search(r"One-time password: (\S+)", page).group(1)
    c = TestClient(client.app)
    login(c, email, pw)
    return c, cid


USERLIST = ("Employee ID,Full_Name,Email,Status,Created Date,Last Login\n"
            "U001,Ann Lee,ann@x.example,Active,01/03/2025,03/12/2026 09:15\n"
            "U002,Bo Ray,bo@x.example,Disabled,02/03/2025,\n"
            "U003,Cy Day,cy@x.example,Active,03/03/2025,05/12/2026 17:40\n"
            "U003,Cy Day,cy@x.example,Active,03/03/2025,05/12/2026 17:40\n"          # exact duplicate
            "U004,Di Fox,di@x.example,active,not known,08/12/2026 08:00\n")          # a bad date


def test_pages_need_sign_in(client):
    for path in ("/", "/upload", "/ask", "/admin", "/health"):
        r = client.get(path, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/login"


def test_wrong_password_is_refused(client):
    r = login(client, "admin@test.local", "nope")
    assert r.status_code == 200 and "match" in r.text


def test_demo_client_with_sample_data(client):
    c = TestClient(client.app)
    assert login(c, "admin@test.local", "admin-pass-123").headers["location"] == "/admin"
    c.post("/admin/clients", data={"name": "Northgate Facilities", "demo": "1"})
    page = c.post("/admin/sample", data={"client_id": "northgate-facilities"}).text
    assert "Sample data loaded: 7 tables" in page
    overview = c.get("/").text
    assert "Your gold layer" in overview and "Illustrative data" in overview
    assert "hr_employees" in overview and "ta_clockings" in overview


def test_a_user_list_becomes_a_clean_gold_table(client):
    c, cid = new_client_user(client, "Rapport Test", "ops@rapport.example")
    assert "No data yet" in c.get("/").text
    page = c.post("/upload", files=[("files", ("db_userlist_2026-12-08.csv", USERLIST.encode(), "text/csv"))]).text
    assert "Gold is up to date" in page and "db_userlist_2026_12_08" in page
    from app import gold, pipeline
    d = pipeline.get_dataset(cid, "db_userlist_2026_12_08")
    cols = {c["name"]: c for c in d["columns"]}
    assert list(cols) == ["employee_id", "full_name", "email", "status", "created_date", "last_login"]
    assert cols["full_name"]["personal"] and cols["email"]["personal"] and not cols["status"]["personal"]
    assert cols["employee_id"]["type"] == "text" and cols["created_date"]["type"] == "date"
    assert cols["last_login"]["type"] == "timestamp" and cols["created_date"]["bad"] == 1
    assert d["withheld"] == []                                         # personal columns stay unless the client hides them
    assert d["rows"] == 4                                              # the duplicate row is removed
    _, rows = gold.query(cid, 'select created_date, last_login from gold."db_userlist_2026_12_08" where employee_id = \'U001\'')
    assert rows[0] == [date(2025, 3, 1), datetime(2026, 12, 3, 9, 15)]  # UK dates read day first
    health = {h["check"]: h for h in d["health"]}
    assert health["Duplicate rows removed"]["issues"] == 1
    assert health["Values that did not fit their column's type (left empty)"]["issues"] == 1
    # every screen shows it
    overview = c.get("/").text
    assert "db_userlist_2026-12-08.csv" in overview and "Rows in gold" in overview and ">4<" in overview
    assert "Duplicate rows removed" in c.get("/health").text
    ds = c.get("/datasets/db_userlist_2026_12_08").text
    assert "created_date" in ds and "Choose what's used in analysis" in ds and "Personal" in ds and "Ann Lee" in ds
    # the client hides the email column: it leaves gold, the original file keeps it, and it can come back
    c.post("/datasets/db_userlist_2026_12_08/columns", data={"keep": ["Employee ID", "Full_Name", "Status", "Created Date", "Last Login"]})
    d = pipeline.get_dataset(cid, "db_userlist_2026_12_08")
    assert d["withheld"] == ["Email"] and "email" not in [c["name"] for c in d["columns"]]
    assert "ann@x.example" in (pipeline.landing_dir(cid) / f"{d['id']}.csv").read_text()
    c.post("/datasets/db_userlist_2026_12_08/columns", data={"keep": ["Employee ID", "Full_Name", "Email", "Status", "Created Date", "Last Login"]})
    assert "email" in [c["name"] for c in pipeline.get_dataset(cid, "db_userlist_2026_12_08")["columns"]]


def test_ai_answers_from_the_uploaded_data(client):
    c, cid = new_client_user(client, "Rapport Ask", "ask@rapport.example")
    c.post("/upload", files=[("files", ("db_userlist_2026-12-08.csv", USERLIST.encode(), "text/csv"))])
    page = c.post("/ask", data={"question": "How many active employees do we have against inactive?", "focus": ""}).text
    assert "Active: 3" in page and "Disabled: 1" in page                   # 'active' and 'Active' both count
    page = c.post("/ask", data={"question": "What data have I uploaded?"}).text
    assert "db_userlist_2026-12-08.csv" in page
    from app import agent, pipeline
    prompt = agent.system_prompt("Rapport", pipeline.datasets(cid))
    assert 'gold."db_userlist_2026_12_08"' in prompt and "status (text" in prompt and "Active (3)" in prompt
    assert "full_name (text, personal" in prompt and "Ann Lee" not in prompt        # names queryable, not listed up front


def test_ask_picker_lists_newest_first_and_can_focus(client):
    c, cid = new_client_user(client, "Picker Co", "ops@picker.example")
    c.post("/upload", files=[("files", ("older_sites.csv", b"Site Code,Region\nS1,North\nS2,South\n", "text/csv"))])
    c.post("/upload", files=[("files", ("newer_tickets.csv", b"Ticket Ref,Priority\nT1,High\nT2,Low\n", "text/csv"))])
    page = c.get("/ask").text
    assert "Search file names" in page and "All my data (2 tables)" in page
    assert page.index("newer_tickets.csv") < page.index("older_sites.csv")
    page = c.get("/ask?focus=older_sites").text
    assert 'value="older_sites"' in page and 'id="picker-current">older_sites.csv' in page
    from app import agent, pipeline
    prompt = agent.system_prompt("Picker Co", pipeline.datasets(cid), "older_sites")
    assert 'chose to ask about gold."older_sites"' in prompt


def test_same_file_name_replaces_and_remove_rebuilds(client):
    c, cid = new_client_user(client, "Replace Co", "ops@replace.example")
    c.post("/upload", files=[("files", ("users.csv", b"User ID,Status\n1,Active\n", "text/csv"))])
    page = c.post("/upload", files=[("files", ("users.csv", b"User ID,Status\n1,Active\n2,Active\n", "text/csv"))]).text
    assert "Replaced the earlier copy" in page
    from app import pipeline
    assert len(pipeline.read_files(cid)) == 1 and pipeline.datasets(cid)[0]["rows"] == 2
    c.post(f"/files/{pipeline.read_files(cid)[0]['id']}/remove")
    assert pipeline.datasets(cid) == [] and "No data yet" in c.get("/").text


def test_clients_never_see_each_other(client):
    c, cid = new_client_user(client, "Other Co", "fd@other.example")
    page = c.get("/").text
    assert "Other Co" in page and "No data yet" in page and "hr_employees" not in page
    assert c.post("/admin/view", data={"client_id": "northgate-facilities"}, follow_redirects=False).status_code == 303
    assert "hr_employees" not in c.get("/").text
    assert c.get("/datasets/hr_employees", follow_redirects=False).status_code == 303


def test_sql_guard():
    import pytest
    from app import gold
    for bad in ['drop table gold."hr_employees"', "select 1; select 2", "select * from read_csv('/etc/passwd')",
                "attach 'x.db'", "copy gold.data_health to 'x.csv'"]:
        with pytest.raises(gold.QueryError):
            gold.query("northgate-facilities", bad)
    cols, rows = gold.query("northgate-facilities", "select count(*) as n from gold.data_health")
    assert rows[0][0] > 0


def test_an_older_build_is_rebuilt_on_view(client):
    from app import pipeline
    (pipeline.client_dir("northgate-facilities") / "build_version").write_text("old")
    c = TestClient(client.app)
    login(c, "admin@test.local", "admin-pass-123")
    c.post("/admin/view", data={"client_id": "northgate-facilities"})
    assert "ta_clockings" in c.get("/").text
    assert (pipeline.client_dir("northgate-facilities") / "build_version").read_text() == pipeline.BUILD_VERSION


def test_sample_data_only_for_demo_clients(client):
    c = TestClient(client.app)
    login(c, "admin@test.local", "admin-pass-123")
    page = c.get("/admin").text
    assert page.count('action="/admin/sample"') == 1
    page = c.post("/admin/sample", data={"client_id": "other-co"}).text
    assert "only be loaded into a demo client" in page
    c.post("/admin/view", data={"client_id": "other-co"})
    assert "Illustrative data" not in c.get("/").text


def test_old_database_marks_northgate_as_demo(tmp_path, monkeypatch):
    import sqlite3
    from app import config, store
    monkeypatch.setattr(config, "DATA_ROOT", tmp_path)
    con = sqlite3.connect(tmp_path / "platform.sqlite")
    con.executescript("create table clients (client_id text primary key, name text not null, created_at text not null);"
                      "insert into clients values ('northgate-facilities', 'Northgate Facilities', 'x');"
                      "insert into clients values ('real-co', 'Real Co', 'x');")
    con.commit(); con.close()
    store.init()
    assert store.get_client("northgate-facilities")["is_demo"] == 1
    assert store.get_client("real-co")["is_demo"] == 0


def test_the_gold_format_reads_common_values():
    from app import profile as p
    assert p.snake("Full Name") == "full_name" and p.snake("EmployeeID") == "employee_id" and p.snake("2025 Total") == "c_2025_total"
    assert p.infer_type("Created", ["03/11/2026", "2026-11-04", "5 Nov 2026"]) == "date"
    assert p.PARSE["date"]("03/11/2026") == date(2026, 11, 3)
    assert p.infer_type("Amount", ["£1,200.50", "£30", "(£12.00)"]) == "money" and p.PARSE["money"]("(£12.00)") == -12.0
    assert p.infer_type("Payroll No", ["007", "012", "100"]) == "text"          # IDs keep their zeros
    assert p.infer_type("Count", ["1", "2", "3,400"]) == "integer"
    assert p.infer_type("Rate", ["13.50", "12", "15.1"]) == "decimal"
    assert p.infer_type("Done", ["Yes", "No", "yes"]) == "boolean"
    assert p.infer_type("Margin", ["12.5%", "8%"]) == "percent"
    assert p.infer_type("Status", ["Active", "Inactive"]) == "text"
    assert p.clean("  n/a ") is None and p.clean(" a   b ") == "a b"
    assert p.is_personal("Email Address") and p.is_personal("Surname") and p.is_personal("Contact", ["a@b.com"] * 5)
    assert not p.is_personal("Site Name") and not p.is_personal("Client Name") and not p.is_personal("Job Title")


def test_files_uploaded_before_this_version_show_on_every_page(client):
    """An upload saved by the previous version (no rows_in_file, old mapping fields) must not break any screen."""
    import json
    from app import pipeline
    c, cid = new_client_user(client, "Old Upload Co", "ops@oldupload.example")
    d = pipeline.client_dir(cid)
    (d / "landing").mkdir(parents=True, exist_ok=True)
    (d / "landing" / "abc123.csv").write_text("Employee ID,Status\n1,Active\n2,Disabled\n")
    (d / "files.json").write_text(json.dumps([{"id": "abc123", "filename": "db_userlist_2026-12-08.csv",
        "uploaded_at": "2026-12-09T23:47:00+00:00", "rows": 2, "headers": ["Employee ID", "Status"],
        "dataset": "absence", "mapping": {}, "method": "names", "built_status": None}]))
    (d / "build_version").unlink(missing_ok=True)
    for path in ("/", "/health", "/upload", "/ask", "/datasets/db_userlist_2026_12_08"):
        r = c.get(path)
        assert r.status_code == 200, path
        assert "db_userlist" in r.text, path


def test_a_chart_is_drawn_when_the_ai_compares_groups_without_one():
    from datetime import date
    from app import agent
    chart = agent.auto_chart((["status", "count"], [["Inactive", 1205], ["Active", 1144]]))
    assert chart["type"] == "bar" and chart["x"] == ["Inactive", "Active"] and chart["series"][0]["values"] == [1205, 1144]
    line = agent.auto_chart((["month", "records"], [[date(2026, 10, 1), 5], [date(2026, 11, 1), 8]]))
    assert line["type"] == "line"
    assert agent.auto_chart((["count"], [[3]])) is None                    # a single number: no chart
    assert agent.auto_chart((["a", "b"], [["x", "y"], ["z", "w"]])) is None  # nothing to measure


def test_questions_can_be_removed_or_cleared(client):
    c, cid = new_client_user(client, "Clear Co", "ops@clear.example")
    c.post("/upload", files=[("files", ("users.csv", b"User ID,Status\n1,Active\n2,Disabled\n", "text/csv"))])
    c.post("/ask", data={"question": "What data have I uploaded?"})
    c.post("/ask", data={"question": "How many active against inactive?"})
    from app import store
    chats = store.recent_chats(cid, "ops@clear.example")
    assert len(chats) == 2 and "Clear all" in c.get("/ask").text
    c.post("/ask/clear", data={"chat_id": str(chats[0]["id"])})
    assert [x["question"] for x in store.recent_chats(cid, "ops@clear.example")] == ["What data have I uploaded?"]
    c.post("/ask/clear", data={})
    assert store.recent_chats(cid, "ops@clear.example") == [] and "Clear all" not in c.get("/ask").text


def test_a_summary_keeps_all_its_text_and_several_charts(client, monkeypatch):
    """The model writes findings between its queries and ends with a short line: nothing is lost, every chart shows."""
    import json as _json
    from types import SimpleNamespace as NS
    from app import agent, config
    c, cid = new_client_user(client, "Summary Co", "ops@summary.example")
    c.post("/upload", files=[("files", ("users.csv", b"User ID,Status,Type\n1,Active,User\n2,Inactive,User\n"
                                                     b"3,Active,Manager\n4,Active,User\n", "text/csv"))])
    def call(i, name, args):
        return NS(id=f"c{i}", function=NS(name=name, arguments=_json.dumps(args)))
    script = [
        NS(content="Most accounts are active: 3 of 4.", tool_calls=[call(1, "run_sql", {"sql": 'select status, count(*) as n from gold."users" group by 1 order by 1'})]),
        NS(content="", tool_calls=[call(2, "show_chart", {"type": "bar", "title": "By status", "x_column": "status", "y_columns": ["n"]})]),
        NS(content="Users outnumber managers three to one.", tool_calls=[call(3, "run_sql", {"sql": 'select type, count(*) as n from gold."users" group by 1 order by 1'})]),
        NS(content="", tool_calls=[call(4, "show_chart", {"type": "bar", "title": "By type", "x_column": "type", "y_columns": ["n"]})]),
        NS(content="Let me know if you want more detail.", tool_calls=None),
    ]
    class Fake:
        def __init__(self):
            self.chat = NS(completions=NS(create=lambda **kw: NS(choices=[NS(message=script.pop(0))])))
    monkeypatch.setattr(config, "AI_PROVIDER", "azure_openai")
    monkeypatch.setattr(agent, "_azure_client", lambda: Fake())
    a = agent.ask(cid, "Summary Co", "Give me a summary with graphs")
    assert "3 of 4" in a["text"] and "three to one" in a["text"] and "more detail" in a["text"]
    assert [ch["title"] for ch in a["charts"]] == ["By status", "By type"]


def test_only_new_files_are_rebuilt(client):
    c, cid = new_client_user(client, "Fast Co", "ops@fast.example")
    c.post("/upload", files=[("files", ("a.csv", b"ID,Status\n1,Active\n", "text/csv"))])
    from app import pipeline
    built_a = pipeline.get_dataset(cid, "a")["built_at"]
    r = None
    c.post("/upload", files=[("files", ("b.csv", b"ID,Team\n1,North\n", "text/csv"))])
    assert pipeline.get_dataset(cid, "a")["built_at"] == built_a          # a kept as it was
    assert {d["table"] for d in pipeline.datasets(cid)} == {"a", "b"}
    r = pipeline.build(cid)
    assert r["rebuilt"] == 0 and r["tables"] == 2
    assert pipeline.build(cid, full=True)["rebuilt"] == 2
    from app import gold
    assert gold.query(cid, 'select count(*) from gold.data_health')[1][0][0] > 0


def test_charts_split_by_a_group_and_refuse_unreadable_layouts():
    import pytest
    from app import charts, agent
    rows = [["Monolingual", "User", 780], ["Monolingual", "Manager", 100], ["Bilingual", "User", 170], ["Bilingual", "Manager", 22]]
    ch = charts.build(["language", "user_type", "n"], rows, "bar", "language", ["n"], "Language by user type", "user_type")
    assert ch["x"] == ["Monolingual", "Bilingual"] and [s["name"] for s in ch["series"]] == ["User", "Manager"]
    assert ch["series"][1]["values"] == [100, 22]
    with pytest.raises(ValueError, match="appears more than once"):
        charts.build(["language", "user_type", "n"], rows, "bar", "language", ["n"], "t")
    with pytest.raises(ValueError, match="too many to read"):
        charts.build(["job", "n"], [[f"Job {i}", i] for i in range(40)], "bar", "job", ["n"], "t")
    auto = agent.auto_chart((["language", "user_type", "n"], rows))
    assert auto and len(auto["series"]) == 2
    from app.main import answer_html
    assert str(answer_html("1. **Age** <b>x</b>\nnext")) == "1. <strong>Age</strong> &lt;b&gt;x&lt;/b&gt;<br>next"


def test_monthly_revenue_for_several_partners(client):
    """Your question: a month number column (202604) and five partners on one line chart."""
    from datetime import date
    from app import charts, gold, pipeline, profile
    assert profile.infer_type("Short DateNum", ["202604", "202605", "202606"]) == "date"
    assert profile.PARSE["date"]("202604") == date(2026, 4, 1) and profile.PARSE["date"]("20260415") == date(2026, 4, 15)
    assert profile.infer_type("Total", ["202604", "1500", "37"]) == "integer"        # ordinary numbers stay numbers
    c, cid = new_client_user(client, "Revenue Co", "ops@revenue.example")
    csv = "Short DateNum,Service Partner,Total Monthly RR\n" + "\n".join(
        f"2026{m:02d},{p},{1000 * (i + 1) + m}" for m in range(4, 10) for i, p in enumerate(
            ["Anchor", "Bidvest", "Equans", "Rapport", "ANSA"]) if not (p == "ANSA" and m < 8))
    c.post("/upload", files=[("files", ("revenue.csv", csv.encode(), "text/csv"))])
    cols, rows = gold.query(cid, 'select short_date_num, service_partner, sum(total_monthly_rr) as revenue '
                                 'from gold."revenue" group by 1, 2 order by 1, 2')
    assert rows[0][0] == date(2026, 4, 1)
    ch = charts.build(cols, rows, "line", "short_date_num", ["revenue"], "Monthly revenue by partner", "service_partner")
    assert len(ch["series"]) == 5 and ch["x"][0] == "Apr 2026"
    ansa = next(s for s in ch["series"] if s["name"] == "ANSA")
    assert ansa["values"][:4] == [None] * 4                          # absent months are gaps, not zero
    svg = str(charts.render(ch))
    assert svg.count("<polyline") == 5 and "ANSA" in svg
    import pytest
    with pytest.raises(ValueError, match="Use a line chart"):
        charts.build(cols, rows, "bar", "short_date_num", ["revenue"], "t", "service_partner")


def _signed_in_with_users(client, name, email):
    c, cid = new_client_user(client, name, email)
    rows = "Employee ID,Status,Team,Created Date\n" + "\n".join(
        f"E{i:03d},{'Active' if i % 4 else 'Inactive'},{['North', 'South', 'East'][i % 3]},0{1 + i % 9}/0{1 + i % 6}/2026"
        for i in range(1, 61))
    c.post("/upload", files=[("files", ("staff.csv", rows.encode(), "text/csv"))])
    return c, cid


def test_ask_builds_a_saved_dashboard_that_reruns(client):
    from app import pipeline, store
    c, cid = _signed_in_with_users(client, "Dash Co", "ops@dash.example")
    page = c.post("/ask", data={"question": "Build a dashboard of staff.csv"}).text
    assert "Dashboard saved: Summary of staff.csv" in page
    board = store.list_dashboards(cid)[0]
    kinds = [t["kind"] for t in board["tiles"]]
    assert kinds[:2] == ["kpi", "kpi"] and "chart" in kinds and kinds[-1] == "table"
    view = c.get(f"/dashboards/{board['id']}").text
    assert ">60<" in view and "Records by status" in view and "<svg" in view and "How this is worked out" in view
    assert "Dashboards" in c.get("/dashboards").text
    # a new upload with the same name: the dashboard shows the new numbers without being rebuilt
    more = "Employee ID,Status,Team,Created Date\n" + "\n".join(f"E{i:03d},Active,North,01/01/2026" for i in range(1, 76))
    c.post("/upload", files=[("files", ("staff.csv", more.encode(), "text/csv"))])
    assert ">75<" in c.get(f"/dashboards/{board['id']}").text
    # tile controls
    n = len(board["tiles"])
    c.post(f"/dashboards/{board['id']}/tiles/0/down")
    assert store.get_dashboard(cid, board["id"])["tiles"][1]["title"] == "Records"
    c.post(f"/dashboards/{board['id']}/tiles/0/remove")
    assert len(store.get_dashboard(cid, board["id"])["tiles"]) == n - 1
    c.post(f"/dashboards/{board['id']}/rename", data={"title": "Staff at a glance"})
    assert store.get_dashboard(cid, board["id"])["title"] == "Staff at a glance"


def test_a_tile_that_stops_working_says_why_and_the_rest_still_show(client):
    from app import dashboards, store
    c, cid = _signed_in_with_users(client, "Break Co", "ops@break.example")
    good = dashboards.make_tile(cid, {"kind": "kpi", "title": "Staff", "sql": 'select count(*) as n from gold."staff"'})
    bad = {"kind": "kpi", "title": "Old file", "sql": 'select count(*) as n from gold."gone"'}
    bid = store.create_dashboard(cid, "Mixed", [good, bad], "ops@break.example")
    page = c.get(f"/dashboards/{bid}").text
    assert ">60<" in page and "This tile no longer works" in page


def test_pin_a_chart_from_an_answer(client):
    from app import store
    c, cid = _signed_in_with_users(client, "Pin Co", "ops@pin.example")
    c.post("/ask", data={"question": "How many active against inactive?"})
    chat = store.recent_chats(cid, "ops@pin.example")[0]
    assert 'action="/dashboards/pin"' in c.get("/ask").text
    r = c.post("/dashboards/pin", data={"chat_id": chat["id"], "chart_index": 0, "dashboard_id": "", "new_title": ""},
               follow_redirects=False)
    bid = int(r.headers["location"].rsplit("/", 1)[1])
    board = store.get_dashboard(cid, bid)
    assert board["title"] == "My dashboard" and board["tiles"][0]["kind"] == "chart"
    c.post("/dashboards/pin", data={"chat_id": chat["id"], "chart_index": 0, "dashboard_id": str(bid)})
    assert len(store.get_dashboard(cid, bid)["tiles"]) == 2


def test_dashboards_stay_with_their_client(client):
    from app import store
    a, acid = _signed_in_with_users(client, "Owner Co", "ops@owner.example")
    a.post("/ask", data={"question": "Build a dashboard"})
    bid = store.list_dashboards(acid)[0]["id"]
    b, bcid = new_client_user(client, "Snoop Co", "ops@snoop.example")
    assert b.get(f"/dashboards/{bid}", follow_redirects=False).status_code == 303
    b.post(f"/dashboards/{bid}/delete")
    b.post(f"/dashboards/{bid}/tiles/0/remove")
    assert store.get_dashboard(acid, bid) and len(store.get_dashboard(acid, bid)["tiles"]) >= 4


def test_the_ai_builds_a_dashboard_and_fixes_a_refused_tile(client, monkeypatch):
    import json as _json
    from types import SimpleNamespace as NS
    from app import agent, config, store
    c, cid = _signed_in_with_users(client, "Ai Dash Co", "ops@aidash.example")
    def call(i, name, args):
        return NS(id=f"c{i}", function=NS(name=name, arguments=_json.dumps(args)))
    t = 'gold."staff"'
    script = [
        NS(content="", tool_calls=[call(1, "create_dashboard", {"title": "Staff overview"})]),
        NS(content="", tool_calls=[call(2, "add_dashboard_tile", {"kind": "kpi", "title": "Active staff",
            "sql": f"select status, count(*) as n from {t} group by 1"})]),            # two rows: refused
        NS(content="", tool_calls=[call(3, "add_dashboard_tile", {"kind": "kpi", "title": "Active staff",
            "sql": f"select count(*) filter (where status = 'Active') as active, count(*) as total from {t}",
            "value_column": "active"})]),
        NS(content="", tool_calls=[call(4, "add_dashboard_tile", {"kind": "chart", "title": "Staff by team and status",
            "sql": f"select team, status, count(*) as n from {t} group by 1, 2 order by 1, 2", "chart_type": "bar",
            "x_column": "team", "y_columns": ["n"], "series_column": "status"})]),
        NS(content="Your dashboard shows active staff and the split by team.", tool_calls=None),
    ]
    class Fake:
        def __init__(self):
            self.chat = NS(completions=NS(create=lambda **kw: NS(choices=[NS(message=script.pop(0))])))
    monkeypatch.setattr(config, "AI_PROVIDER", "azure_openai")
    monkeypatch.setattr(agent, "_azure_client", lambda: Fake())
    a = agent.ask(cid, "Ai Dash Co", "Build me a staff dashboard", email="ops@aidash.example")
    assert a["dashboard"]["tiles"] == 2 and a["dashboard"]["title"] == "Staff overview"
    board = store.get_dashboard(cid, a["dashboard"]["id"])
    assert [x["title"] for x in board["tiles"]] == ["Active staff", "Staff by team and status"]
    page = c.get(f"/dashboards/{board['id']}").text
    assert ">45<" in page and "Staff by team and status" in page


def test_admin_can_delete_a_client_and_everything_it_owns(client):
    from app import pipeline, store
    c, cid = _signed_in_with_users(client, "Gone Co", "ops@gone.example")
    c.post("/ask", data={"question": "Build a dashboard"})
    assert pipeline.client_dir(cid).exists() and store.list_dashboards(cid)
    admin = TestClient(client.app)
    login(admin, "admin@test.local", "admin-pass-123")
    # a client user cannot delete
    assert c.post(f"/admin/clients/{cid}/delete", follow_redirects=False).status_code == 303 and store.get_client(cid)
    page = admin.post(f"/admin/clients/{cid}/delete").text
    assert "Gone Co" in page and "deleted, with 1 user" in page
    assert store.get_client(cid) is None and store.list_dashboards(cid) == []
    assert not pipeline.client_dir(cid).exists()
    assert login(TestClient(client.app), "ops@gone.example", "x").status_code == 200        # the login is gone
    assert store.get_client("northgate-facilities")                                        # others untouched
    # the same name can be set up again, fresh
    admin.post("/admin/clients", data={"name": "Gone Co"})
    assert store.get_client(cid) and not pipeline.read_files(cid)


def test_table_page_shows_ranges_or_counts_never_a_bare_to(client):
    c, cid = new_client_user(client, "Range Co", "ops@range.example")
    rows = "Name,Joined,Hours,Team\n" + "\n".join(f"Person {i},0{1 + i % 9}/03/2026,{30 + i},{'AB'[i % 2]}" for i in range(1, 40))
    c.post("/upload", files=[("files", ("people.csv", rows.encode(), "text/csv"))])
    page = c.get("/datasets/people").text
    assert "39 different values" in page                     # the name column: too many to list
    assert "31 to 69" in page or "31.0 to 69.0" in page       # a number range
    assert "<td style=\"font-size:16px\"> to </td>" not in page
