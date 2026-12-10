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


def test_upload_accepts_any_csv_and_flags_what_it_cannot_use(client):
    pw, _ = test_admin_sets_up_two_clients_and_users.passwords
    c = TestClient(client.app)
    login(c, "ops@northgate.example", pw)
    userlist = b"Email,Last Login\na@x.example,2026-12-01\n"
    page = c.post("/upload", files=[("files", ("db_userlist_2026-12-08.csv", userlist, "text/csv")),
                                    ("files", ("notes.txt", b"hello", "text/plain"))]).text
    assert "Only CSV files" in page
    assert "Needs review" in page and "Employee ID" in page        # kept, with what it lacks named
    assert c.get("/examples/absence").text.startswith("employee_id,absence_start,absence_end,reason")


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
    files = [("files", (p.name.upper(), p.read_bytes(), "text/csv")) for p in sorted(tmp_path.glob("[!_]*.csv"))]
    page = c.post("/upload", files=files).text
    assert "Your overview is up to date" in page and re.search(r"all \d+ data checks passed", page)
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


MESSY = {
    "Staff_Export.csv": "Staff No,Name,Role,Location,Pay Rate,Joined\n"
                        "A1001,Pat Lee,Cleaner,SITE 01,£13.50,03/02/2024\n"
                        "A1002,Sam Roe,Supervisor,site-02,£15.10,15/09/2023\n"
                        "A1003,Kim Day,Cleaner,SITE-01,£12.90,01/06/2025\n",
    "timesheet_nov.csv": "Employee Number,Date,Time In,Time Out,Site\n"
                         "A1001,03/11/2026,06:00,14:00,SITE-01\n"
                         "A1002,03/11/2026,22:00,06:00,Site 02\n"
                         "A1003,04/11/2026,07:00,,site01\n"
                         "A1001,not a date,06:00,14:00,SITE-01\n",
    "locations.csv": "Location Code,Building Name,Contract\nSITE-01,North Tower,C-9\nSITE-02,South Hall,C-9\n",
    "contracts.csv": "Contract,Customer,Monthly Fee,Labour Budget\nC-9,Acme Offices,\"£12,000.00\",\"£9,000\"\n",
}


def test_real_style_messy_files_map_and_build(client):
    """Different column names and formats, no Scheduling, absence or agency files: still builds gold."""
    c = TestClient(client.app)
    login(c, "admin@test.local", "admin-pass-123")
    c.post("/admin/clients", data={"name": "Messy Real Co"})
    c.post("/admin/view", data={"client_id": "messy-real-co"})
    files = [("files", (n, body.encode(), "text/csv")) for n, body in MESSY.items()]
    page = c.post("/upload", files=files).text
    assert page.count(": Recognised as") == 4, page
    assert "Your overview is up to date" in page
    from app import gold
    rows = gold.records("messy-real-co", "select * from gold.gold_contract_month")
    assert len(rows) == 1 and rows[0]["client_name"] == "Acme Offices" and rows[0]["revenue_gbp"] == 12000
    # Pat 8h x 13.50 + Sam 8h overnight x 15.10 + Kim no clock-out, 8h assumed x 12.90
    assert round(rows[0]["direct_labour_gbp"], 2) == round(8 * 13.5 + 8 * 15.1 + 8 * 12.9, 2)
    health = {(h["source_system"], h["check_name"]): h["issue_count"]
              for h in gold.records("messy-real-co", "select * from gold.gold_data_health")}
    assert health[("Time & Attendance (T&A)", "Rows we could not read (bad dates or amounts)")] == 1
    health = {k[1]: v for k, v in health.items()}
    assert health["Missing clock-out (8 hours assumed)"] == 1
    assert health["Clockings at sites not in the site list"] == 0


def test_person_can_fix_a_mapping(client):
    c = TestClient(client.app)
    login(c, "admin@test.local", "admin-pass-123")
    c.post("/admin/view", data={"client_id": "messy-real-co"})
    odd = b"Ref,Hrs Rate,Who\nA1001,14.00,Pat\n"
    c.post("/upload", files=[("files", ("odd.csv", odd, "text/csv"))])
    from app import pipeline
    f = next(f for f in pipeline.read_files("messy-real-co") if f["filename"] == "odd.csv")
    page = c.get(f"/files/{f['id']}?dataset=employees").text
    assert "Hourly pay rate" in page and "Hrs Rate" in page
    c.post(f"/files/{f['id']}", data={"dataset": "employees", "field:employee_id": "Ref", "field:hourly_rate": "Hrs Rate"})
    f = pipeline.get_file("messy-real-co", f["id"])
    assert f["dataset"] == "employees" and f["mapping"] == {"employee_id": "Ref", "hourly_rate": "Hrs Rate"}
    assert pipeline.files_view("messy-real-co")[0]["status"] == "Ready"


def test_converter_reads_common_formats_and_refuses_nonsense():
    from app import normalise as n
    assert n.parse_date("03/11/2026").isoformat() == "2026-11-03"
    assert n.parse_date("2026-11-03").isoformat() == "2026-11-03"
    assert n.parse_date("3 Nov 2026").isoformat() == "2026-11-03"
    assert n.parse_datetime("2026-11-03T06:05:00").hour == 6
    assert n.parse_money("£1,234.50") == 1234.5 and n.parse_money("(250.00)") == -250
    assert n.cover_type("Agency staff", "") == "Agency" and n.cover_type("", "EMP1") == "Direct"
    rows, skipped = n.standard_rows("employees", {"employee_id": "id", "hourly_rate": "rate"},
                                    b"id,rate\nE1,13.50\nE2,\"15,10\"\nE3,\n")
    assert [r[0] for r in rows] == ["E1", "E3"] and skipped == 1     # 1,510 an hour is refused; no rate is kept blank


def test_a_user_list_alone_builds_people_figures_and_the_ai_can_use_them(client):
    """A client who sends only an employee list still gets an overview, a health page and answers."""
    login(client, "admin@test.local", "admin-pass-123")
    client.post("/admin/clients", data={"name": "People Only Ltd"})
    page = client.post("/admin/users", data={"client_id": "people-only-ltd", "email": "hr@peopleonly.example"}).text
    pw = re.search(r"One-time password: (\S+)", page).group(1)
    client.post("/logout")
    c = TestClient(client.app)
    login(c, "hr@peopleonly.example", pw)
    assert "Nothing has been built yet" in c.get("/health").text
    rows = ["User ID,Full Name,Job Title,Status,Created"] + [
        f"{i},Person {i},{'Cleaner' if i % 3 else 'Supervisor'},{'Active' if i % 4 else 'Inactive'},01/02/2025"
        for i in range(1, 41)] + ["41,Person 41,Cleaner,,01/02/2025"]
    page = c.post("/upload", files=[("files", ("db_userlist_2026-12-08.csv", "\n".join(rows).encode(), "text/csv"))]).text
    assert "People (HR): employees" in page and "In your overview" in page
    overview = c.get("/").text
    assert "People on the list" in overview and ">41<" in overview and ">30<" in overview and ">10<" in overview
    assert "Add more to see contract figures" in overview
    health = c.get("/health").text
    assert "db_userlist_2026-12-08.csv" in health and "Nothing has been built" not in health
    from app import agent, gold
    facts = agent.data_facts("people-only-ltd")
    assert "Employees by status_group: Active: 30; Inactive: 10; Not stated: 1" in facts
    assert "gold.gold_contract_month: 0" in facts
    _, out = gold.query("people-only-ltd", "select count(*) from gold.gold_employees where status_group = 'Active'")
    assert out[0][0] == 30
    assert "Person" not in str(gold.query("people-only-ltd", "select * from gold.gold_employees")[1])   # no names in gold


def test_health_page_for_a_built_client(client):
    pw, _ = test_admin_sets_up_two_clients_and_users.passwords
    c = TestClient(client.app)
    login(c, "ops@northgate.example", pw)
    page = c.get("/health").text
    assert "Checks on your last build" in page and "Time &amp; Attendance (T&amp;A)" in page
