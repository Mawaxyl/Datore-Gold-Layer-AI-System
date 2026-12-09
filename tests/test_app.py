"""End-to-end checks of the web app with the demo AI. Runs the real dbt pipeline (about 10 seconds)."""

import re

from fastapi.testclient import TestClient


def login(c, email, password):
    return c.post("/login", data={"email": email, "password": password}, follow_redirects=False)


def test_pages_need_sign_in(client):
    for path in ("/", "/upload", "/ask", "/admin"):
        r = client.get(path, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/login"


def test_wrong_password_is_refused(client):
    r = login(client, "admin@test.local", "nope")
    assert r.status_code == 200 and "match" in r.text


def test_admin_sets_up_two_clients_and_users(client):
    assert login(client, "admin@test.local", "admin-pass-123").headers["location"] == "/admin"
    client.post("/admin/clients", data={"name": "Northgate Facilities", "demo": "1"})
    client.post("/admin/clients", data={"name": "Acme Cleaning"})
    page = client.post("/admin/users", data={"client_id": "northgate-facilities", "email": "ops@northgate.example",
                                             "name": "Ops"}).text
    pw = re.search(r"One-time password: (\S+)", page).group(1)
    page2 = client.post("/admin/users", data={"client_id": "acme-cleaning", "email": "fd@acme.example"}).text
    pw2 = re.search(r"One-time password: (\S+)", page2).group(1)
    client.post("/admin/sample", data={"client_id": "northgate-facilities"})
    client.post("/logout")
    test_admin_sets_up_two_clients_and_users.passwords = (pw, pw2)


def test_client_sees_own_overview(client):
    pw, _ = test_admin_sets_up_two_clients_and_users.passwords
    c = TestClient(client.app)
    assert login(c, "ops@northgate.example", pw).headers["location"] == "/"
    page = c.get("/").text
    assert "Northgate Facilities" in page
    assert "Harbour Point Estates" in page          # a contract from the gold layer
    assert "Agency spend rose sharply" in page      # the planted story is found
    assert "Data health" in page


def test_other_client_sees_nothing_of_northgate(client):
    _, pw2 = test_admin_sets_up_two_clients_and_users.passwords
    c = TestClient(client.app)
    login(c, "fd@acme.example", pw2)
    page = c.get("/").text
    assert "Acme Cleaning" in page and "No data yet" in page
    assert "Harbour Point" not in page
    # a client user cannot switch clients through the admin route
    assert c.post("/admin/view", data={"client_id": "northgate-facilities"}, follow_redirects=False).status_code == 303
    assert "Harbour Point" not in c.get("/").text


def test_ask_demo_answers_from_real_figures(client):
    pw, _ = test_admin_sets_up_two_clients_and_users.passwords
    c = TestClient(client.app)
    login(c, "ops@northgate.example", pw)
    page = c.post("/ask", data={"question": "Why did agency spend jump?"}).text
    assert "Harbour Point Estates" in page and "Harbour Point Tower" in page
    assert "Show how this was worked out" in page


def test_upload_recognises_files_and_rejects_others(client):
    pw, _ = test_admin_sets_up_two_clients_and_users.passwords
    c = TestClient(client.app)
    login(c, "ops@northgate.example", pw)
    good = b"invoice_no,site_code,week_commencing,hours,amount_gbp\nAG-1,HPT-01,2026-11-02,8,188.00\n"
    page = c.post("/upload", files=[("files", ("agency.csv", good, "text/csv")),
                                    ("files", ("notes.txt", b"hello", "text/plain")),
                                    ("files", ("mystery.csv", b"a,b\n1,2\n", "text/csv"))]).text
    assert "Recognised as Finance" in page
    assert "Only CSV files" in page
    assert "could not tell which system" in page
    broken = b"invoice_no,site_code\nAG-1,HPT-01\n"
    page = c.post("/upload", files=[("files", ("broken.csv", broken, "text/csv"))]).text
    assert "missing columns: week_commencing, hours, amount_gbp" in page
    t = c.get("/templates/hr_absence.csv")
    assert t.status_code == 200 and t.text.startswith("employee_id,absence_start,absence_end,reason")


def test_sql_guard():
    import pytest
    from app import gold
    for bad in ["drop table gold.gold_data_health", "select 1; select 2", "select * from bronze.bronze_hr_employees",
                "select * from read_csv('/etc/passwd')", "attach 'x.db'"]:
        with pytest.raises(gold.QueryError):
            gold.query("northgate-facilities", bad)
    cols, rows = gold.query("northgate-facilities", "select count(*) as n from gold.gold_contract_month")
    assert rows[0][0] == 12


def test_upload_all_seven_files_builds_the_overview(client, tmp_path):
    """The real-data path: a client with no sample data uploads their own seven exports."""
    import sys
    from app import config
    sys.path.insert(0, str(config.REPO_ROOT / "data_gen"))
    import generate
    generate.main(tmp_path, seed=7)
    c = TestClient(client.app)
    login(c, "admin@test.local", "admin-pass-123")
    c.post("/admin/clients", data={"name": "Upload Test Ltd"})
    c.post("/admin/view", data={"client_id": "upload-test-ltd"})
    files = [("files", (p.name.upper(), p.read_bytes(), "text/csv")) for p in sorted(tmp_path.glob("*.csv"))]
    page = c.post("/upload", files=files).text
    assert "Your overview is up to date" in page and "all 39 data checks passed" in page
    assert "Harbour Point" in c.get("/").text


def test_ask_demo_draws_a_chart_from_real_figures(client):
    pw, _ = test_admin_sets_up_two_clients_and_users.passwords
    c = TestClient(client.app)
    login(c, "ops@northgate.example", pw)
    page = c.post("/ask", data={"question": "Which site has the highest absence?"}).text
    assert '<figure class="chart"><svg' in page and "Absence rate by site this month" in page
    assert "Harbour Point Tower, absence rate pct: 27.2%" in page     # tooltip carries the real figure


def test_chart_tool_only_draws_from_the_last_query():
    from app import agent
    trace = {"queries": [], "last_table": None, "last_result": None, "chart": None}
    assert "Run a query first" in agent._run_tool("northgate-facilities", "show_chart",
                                                   {"type": "bar", "title": "t", "x_column": "a", "y_columns": ["b"]}, trace)
    agent._run_tool("northgate-facilities", "run_sql",
                    {"sql": "select client_name, revenue_gbp, labour_margin_pct from gold.gold_contract_month "
                            "where month = '2026-11-01'"}, trace)
    bad = agent._run_tool("northgate-facilities", "show_chart",
                          {"type": "bar", "title": "t", "x_column": "client_name", "y_columns": ["made_up"]}, trace)
    assert "not in the last query" in bad and trace["chart"] is None
    mixed = agent._run_tool("northgate-facilities", "show_chart", {"type": "bar", "title": "t", "x_column": "client_name",
                            "y_columns": ["revenue_gbp", "labour_margin_pct"]}, trace)
    assert "share a unit" in mixed
    ok = agent._run_tool("northgate-facilities", "show_chart", {"type": "bar", "title": "Revenue by contract",
                         "x_column": "client_name", "y_columns": ["revenue_gbp"]}, trace)
    assert ok.startswith("Chart added") and len(trace["chart"]["x"]) == 4


def test_ai_is_told_which_months_and_names_exist():
    from app import agent
    facts = agent.data_facts("northgate-facilities")
    assert "months September 2026 to November 2026" in facts and "DATE '2026-11-01'" in facts
    assert "CON-001: Harbour Point Estates" in facts and "HPT-01: Harbour Point Tower" in facts
    assert "Never assume a year" in agent.system_prompt("Northgate", facts)


def test_sample_data_only_for_demo_clients(client):
    c = TestClient(client.app)
    login(c, "admin@test.local", "admin-pass-123")
    page = c.get("/admin").text
    # one Load sample data button: Northgate (demo); Acme and Upload Test are real clients
    assert page.count('action="/admin/sample"') == 1
    page = c.post("/admin/sample", data={"client_id": "acme-cleaning"}).text
    assert "only be loaded into a demo client" in page
    from app import pipeline
    assert not pipeline.warehouse_path("acme-cleaning").exists()


def test_illustrative_label_only_on_demo_clients(client):
    c = TestClient(client.app)
    login(c, "admin@test.local", "admin-pass-123")
    c.post("/admin/view", data={"client_id": "northgate-facilities"})
    assert "Illustrative data" in c.get("/").text
    c.post("/admin/view", data={"client_id": "upload-test-ltd"})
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
