# Datore gold layer demo

A working bronze → silver → gold pipeline for a fictional FM provider ("Northgate Facilities"), built to demo the Datore Data Foundation to execs before it moves into a Datore environment.

**All data is synthetic.** Never put real client data in this repo or in any personal account.

## What's here

```
data_gen/generate.py   Makes messy CSV exports: HR, absence, Time & Attendance (T&A), scheduling, finance
data/raw/              Where the exports land (regenerated, not committed)
data/warehouse.duckdb  The local warehouse (regenerated, not committed)
dbt/                   The pipeline
  models/bronze/       Raw files landed as text, plus client_id and lineage columns
  models/silver/       Cleaned, typed, de-duplicated, people and sites matched
  models/gold/         The standard Datore model (same shape for every client)
  seeds/metric_definitions.csv   Each business metric defined once (the AI agent reads this too)
  tests/               Data tests that fail the build if something is off
agent/                 Next: the AI agent over gold
app/                   Next: the demo UI with sign-in
```

## Run it (Windows, from VS Code's terminal)

```powershell
cd C:\Users\<you>\source\datore-gold-demo
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

python data_gen\generate.py
cd dbt
dbt build --profiles-dir .
```

You should see `PASS=39 ERROR=0`. Re-running is safe: everything rebuilds from the raw files.

Look at the results:

```powershell
python -c "import duckdb; c=duckdb.connect('../data/warehouse.duckdb', read_only=True); print(c.sql('select * from gold.gold_contract_month order by contract_id, month'))"
```

## What the silver layer fixes (the demo's "look what we caught" moment)

| Mess in the raw exports | Fixed in silver |
|---|---|
| Time & Attendance (T&A) uses `7` or `007`, HR uses `EMP0007` | Matched to one person |
| Site codes like `hpt 01`, `Hpt01` | Standardised to `HPT-01` |
| UK date strings, missing clock-outs | Parsed; 8 hours assumed and flagged |
| Duplicate export rows | Removed and counted |
| Rates stored as `£13.50` text | Converted to numbers |
| Clockings from leavers not in HR | Flagged as unmatched |

All of this is counted in `gold.gold_data_health`, which becomes the client's data health score.

## The story planted in the data

Absence at **Harbour Point Tower (HPT-01)** jumps to about 27% in November. Agency shifts there roughly treble, and Harbour Point Estates' (CON-001) agency spend nearly doubles month on month. That's the question for the AI agent in the demo: *"Why did agency spend jump on Harbour Point in November?"*

## Gold tables

| Table | Grain | Key metrics |
|---|---|---|
| `gold_contract_month` | contract × month | revenue, direct and agency labour, budget variance, labour margin %, agency hours % |
| `gold_site_month_workforce` | site × month | shifts scheduled, fill rate %, agency shift %, absence rate % |
| `gold_data_health` | check | issues found, health % |

Every row carries `client_id`, so going multi-client later means loading more clients, not redesigning.

## The web app

```
app/main.py       pages and routes: sign in, Datore admin, Overview, a page per table, Upload data, Data health, Ask your data, Dashboards
app/store.py      the platform's own small database: clients, users, chat history (SQLite)
app/profile.py    the gold format: column names, types, value cleaning, privacy rules (see docs/GOLD_STANDARD.md)
app/pipeline.py   uploads (bronze, kept as they arrived) and the build: one clean gold table per file, plus its health
app/gold.py       read-only queries on a client's gold tables, with the SQL guard rails
app/agent.py      "Ask your data": the AI's tools, Claude / Azure OpenAI providers, and demo mode
app/dashboards.py saved dashboards: KPI, chart and table tiles, each its own query, rerun on every visit
app/templates/    the screens (Datore Design System colours and type)
tests/            end-to-end tests: sign-in, client isolation, upload, gold format, data health, Ask
```

Every client has its own folder and its own warehouse file, so one client's numbers can never appear in another client's screens. Each build goes into a separate file and only replaces the live one when it has finished.

The app builds gold directly in Python and DuckDB. The `dbt/` folder is the earlier contract-metrics model (revenue, labour, margin) for the Northgate sample; it is kept, and tested on GitHub, as the basis for a Datore metrics layer on top of gold later, but the app does not use it.

### Run it on your laptop

```powershell
pip install -r requirements-dev.txt
copy .env.example .env        # then edit .env
python -m uvicorn app.main:app --reload
```

Open http://localhost:8000, sign in with ADMIN_EMAIL / ADMIN_PASSWORD from `.env`, add a client, click **Load sample data**, then **View as client**.

Run the tests with `python -m pytest -q`.

### Ask your data: AI providers

| Setting | What answers questions |
|---|---|
| nothing set | **Demo mode**: fixed rules run real queries and write the answer. No AI, no cost. Labelled on screen |
| `ANTHROPIC_API_KEY` | Claude |
| `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_DEPLOYMENT` | A model you deploy in Azure |

The AI is shown every gold table with its columns, types, ranges and common values, and can only run single read-only SELECT queries on them. Columns that identify a person are marked Personal; they stay in gold unless the client switches them off on the table's page, and the AI is told to prefer counts and summaries over listing individuals.

### Put it online

See [docs/AZURE_SETUP.md](docs/AZURE_SETUP.md). After the one-off set-up, every push to `main` is tested and deployed automatically.
