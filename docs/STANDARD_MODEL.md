# The standard Datore model

Client exports arrive in any layout. Each file is kept exactly as it arrived (bronze), then mapped onto one of the standard datasets below. From there every client goes through the same cleaning (silver) and lands in the same gold tables, so dashboards and the AI work the same way for everyone.

The definition lives in `app/standard_model.py`; this page is generated from it.

## What gold needs

**Gold builds from whatever you send.** Any one dataset is enough to build and to ask the AI about it (for example, an employee list alone gives headcount, active and leavers). **For contract figures** (revenue, labour cost, margin) you need People (HR): employees, Time & Attendance (T&A): clockings, Finance: sites and contracts link, and Finance: contracts.

| System | Dataset | Needed? | Unlocks |
|---|---|---|---|
| Time & Attendance (T&A) | Time & Attendance (T&A): clockings | For contract figures | Hours actually worked and direct labour cost |
| People (HR) | People (HR): employees | For contract figures | Headcount, active and leavers, roles by site; with pay rates, labour cost |
| People (HR) | People (HR): absence | Optional | Absence rate by site |
| Finance | Finance: contracts | For contract figures | Revenue, labour margin and budget variance per contract |
| Finance | Finance: sites and contracts link | For contract figures | Links every site to its contract (needed for any contract figure) |
| Finance | Finance: agency invoices | Optional | Agency spend per contract |
| Scheduling | Scheduling: shifts | Optional | Shift cover, fill rate and agency share of shifts |

## Time & Attendance (T&A): clockings

| Field | Required | Column names we recognise |
|---|---|---|
| Employee ID / payroll number (`employee_ref`) | Yes | payroll no, payroll number, employee id, employee number, emp no, staff id, staff number, badge, badge no, person id, worker id |
| Name (`employee_name`) | No | employee name, name, staff name, full name |
| Site (`site`) | Yes | site, site code, location, site name, building, contract site |
| Date (if separate from the clock times) (`work_date`) | No | date, work date, shift date, clock date, day |
| Clock in (`clock_in`) | Yes | clock in, time in, in, start, start time, clocked in, punch in |
| Clock out (`clock_out`) | No | clock out, time out, out, end, end time, finish, clocked out, punch out |

## People (HR): employees

| Field | Required | Column names we recognise |
|---|---|---|
| Employee ID / payroll number (`employee_id`) | Yes | employee id, employee number, employee no, emp id, emp no, staff id, staff number, staff no, payroll id, payroll number, payroll no, person id, worker id, id, user id, user number, user no |
| Name (`full_name`) | No | full name, name, employee name, staff name, display name |
| Job title / role (`job_title`) | No | job title, role, position, job, grade |
| Home site (`base_site`) | No | base site, home site, site, site code, location, primary site, branch |
| Hourly pay rate (£) (`hourly_rate`) | No (needed for labour cost) | hourly rate, rate, pay rate, hourly pay, rate per hour, base rate, wage rate |
| Start date (`start_date`) | No | start date, date started, joined, hire date, employment start |
| Status (active, leaver…) (`status`) | No | status, employment status, active, is active, enabled, user status, account status, employee status |

## People (HR): absence

| Field | Required | Column names we recognise |
|---|---|---|
| Employee ID / payroll number (`employee_id`) | Yes | employee id, employee number, payroll no, staff id, emp no |
| First day absent (`absence_start`) | Yes | absence start, start date, from, date from, start, date |
| Last day absent (`absence_end`) | No | absence end, end date, to, date to, end, return date |
| Reason (`reason`) | No | reason, absence reason, type, absence type |

## Finance: contracts

| Field | Required | Column names we recognise |
|---|---|---|
| Contract ID (`contract_id`) | Yes | contract id, contract, contract code, contract number, contract no, account |
| End client name (`client_name`) | No | client name, client, customer, customer name, account name, contract name |
| Monthly contract value (£) (`monthly_value_gbp`) | Yes | monthly value gbp, monthly value, monthly revenue, revenue, contract value, monthly fee, value |
| Monthly labour budget (£) (`monthly_labour_budget_gbp`) | No | monthly labour budget gbp, labour budget, monthly labour budget, budget, labor budget, wage budget |

## Finance: sites and contracts link

| Field | Required | Column names we recognise |
|---|---|---|
| Site code (`site_code`) | Yes | site code, site, site id, location code, building code |
| Site name (`site_name`) | No | site name, location name, building name, name |
| Contract ID (`contract_id`) | Yes | contract id, contract, contract code, contract number, contract no, account |

## Finance: agency invoices

| Field | Required | Column names we recognise |
|---|---|---|
| Invoice number (`invoice_no`) | No | invoice no, invoice number, invoice, ref, reference |
| Site (`site_code`) | Yes | site code, site, location |
| Week commencing / date (`week_commencing`) | Yes | week commencing, week starting, w/c, date, invoice date, week |
| Hours (`hours`) | No | hours, total hours, qty, quantity |
| Amount (£, before VAT) (`amount_gbp`) | Yes | amount gbp, amount, net, net amount, total, value, cost |

## Scheduling: shifts

| Field | Required | Column names we recognise |
|---|---|---|
| Shift ID (`shift_id`) | No | shift id, shift ref, id |
| Site (`site_code`) | Yes | site code, site, location |
| Shift date (`shift_date`) | Yes | shift date, date, day |
| Shift name (`shift_name`) | No | shift name, shift, shift type |
| Start time (`start_time`) | Yes | start time, start, from |
| End time (`end_time`) | Yes | end time, end, finish, to |
| Assigned employee (`assigned_employee_id`) | No | assigned employee id, employee id, assigned to, employee, staff id |
| Cover type (direct, agency, unfilled) (`cover_type`) | No | cover type, cover, status, fill status, type |

## How a file is mapped

1. **Column names** are matched against the names above (whole-word matches only).
2. If required fields are still missing and AI is switched on, the **AI suggests** a mapping from the file name, the column names and each column's format (for example "date dd/mm/yyyy"). It never sees the data values.
3. Anyone can **review and change** a mapping on the Upload page. A file that is not needed can be ignored.

## Formats we convert

- Dates: 2026-11-03, 03/11/2026, 03-11-2026, 3 Nov 2026, and dates with times; a separate date column plus time columns also works.
- Clock-outs earlier than the clock-in are read as past midnight.
- Money: £ signs, commas and negative amounts in brackets. Hourly rates outside £1–£300 are treated as misread.
- Cover type: words like agency, temp, open, vacant, direct, covered are understood; with no cover column, a shift with an assigned person is Direct, otherwise Unfilled.
- Site codes match however they are written ("hpt 01", "HPT-01", "Hpt01"). Employees match on the exact ID, or on its number ("007" finds "EMP0007").

Rows that cannot be read are skipped, never guessed, and counted in the client's data health.
