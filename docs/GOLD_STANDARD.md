# The Datore gold standard

Gold is defined by **format**, not by what the data is about. Any CSV a client sends becomes one gold table, and every gold table meets the same standard, so screens, data health and the AI work the same way for any data.

| Layer | What it is |
|---|---|
| Bronze | The file exactly as it arrived. Never changed, so any number can be traced back to it |
| Gold | One clean table per file, in the standard below. Uploading a file with the same name again replaces it |

## The standard every gold table meets

1. **Column names** in lower snake_case (`Full Name` → `full_name`, `EmployeeID` → `employee_id`), unique within the table. The original name is kept alongside.
2. **One type per column**, worked out from the values (the type at least 80% of filled values fit): date, timestamp, time, integer, decimal, money (£), percent, yes/no, or text.
   - UK dates are read day first: `03/11/2026` is 3 November 2026. `2026-11-03` and `3 Nov 2026` also work.
   - £ signs, thousands commas and negative amounts in (brackets) are handled.
   - IDs and codes always stay text, so `007` keeps its zeros.
3. **Values cleaned**: spaces trimmed; blanks and placeholders (`n/a`, `null`, `-`) become empty; one spelling per value, so `active`, `ACTIVE` and `Active` become the most common form.
4. **Exact duplicate rows removed.**
5. **Personal columns are marked, and the client decides**: columns that identify a person (names, emails, phone numbers, addresses, postcodes, dates of birth, NI and bank numbers, and special category data) are marked Personal. They stay in gold by default, so they can be used in analysis. On each table's page the client can switch any column off; it then leaves gold (and so the AI, charts and dashboards) but stays in the original file, and can be switched back on at any time.

A value that does not fit its column's type is left empty and counted, never guessed.

## Data health

Each table is scored against the standard. The score is the average of these checks:

| Check | What it measures |
|---|---|
| Rows with the wrong number of columns | Rows that did not line up with the header |
| Duplicate rows removed | Exact repeats in the file |
| Values that did not fit their column's type | For example "not known" in a date column |
| Empty values | Gaps across the whole table |
| Repeated values in the ID column | When the table has an ID column, IDs that appear more than once |

The results are also a table, `gold.data_health`, so the AI can answer "what did the last upload fix?".
