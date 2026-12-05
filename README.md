# Datore gold layer demo

A working bronze → silver → gold pipeline for a fictional FM provider ("Northgate Facilities"), built to demo the Datore Data Foundation to execs before it moves into a Datore environment.

**All data is synthetic.** Never put real client data in this repo or in any personal account.

## What's here

```
data_gen/generate.py   Makes messy CSV exports: HR, absence, T&A, scheduling, finance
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
| T&A uses `7` or `007`, HR uses `EMP0007` | Matched to one person |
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

## Roadmap for the demo

1. **Data foundation** ✅ this repo
2. **AI agent:** Claude API with read-only tools over the gold schema and `metric_definitions`, plus an MCP server exposing the same tools
3. **Demo app:** sign-in for one demo client, the gold numbers, data health, and an "Ask your data" chat
4. **Hosting:** cheap cloud hosting for the live demo
5. **Fabric port (optional):** swap the dbt target from DuckDB to Fabric and show Power BI on gold
