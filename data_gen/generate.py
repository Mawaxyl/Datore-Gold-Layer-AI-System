"""Synthetic data for a fictional UK FM provider, "Northgate Facilities".

Writes messy CSV exports, the way real client systems hand them over:
  hr_employees.csv, hr_absence.csv           (People / HR system)
  ta_clockings.csv                           (Time & Attendance)
  sched_shifts.csv                           (Scheduling)
  fin_contracts.csv, fin_sites.csv,
  fin_agency_invoices.csv                    (Finance)

Deliberate mess, so the silver layer has real work to show:
  - T&A uses a bare payroll number ("7", "007") where HR uses "EMP0007"
  - T&A site codes come as "hpt 01", "HPT-01 ", "Hpt01"
  - T&A timestamps are dd/mm/yyyy HH:MM, ~1% missing clock-out, ~0.5% duplicates
  - HR rates are sometimes "£13.50" strings, names have stray spaces

Planted story for the demo: absence spikes at Harbour Point in November,
so agency cover and labour cost jump and that contract's margin drops.

All names and companies are invented. No real data.
"""

import argparse
import csv
import random
from datetime import date, datetime, timedelta
from pathlib import Path

START = date(2026, 9, 1)
END = date(2026, 11, 30)
AGENCY_RATE = 23.50  # GBP per hour, charged by the agency

CONTRACTS = [
    # contract_id, client name, target labour margin (revenue and budget are worked out from the staffing)
    ("CON-001", "Harbour Point Estates", 0.17),
    ("CON-002", "Riverside Health Trust", 0.15),
    ("CON-003", "Kingsway Retail Park", 0.19),
    ("CON-004", "Elmfield University", 0.16),
]

SITES = [
    # site_code, site_name, contract_id, staff per shift
    ("HPT-01", "Harbour Point Tower", "CON-001", 4),
    ("HPT-02", "Harbour Point Plaza", "CON-001", 3),
    ("RHT-01", "Riverside General", "CON-002", 4),
    ("RHT-02", "Riverside Clinic", "CON-002", 2),
    ("KRP-01", "Kingsway North", "CON-003", 3),
    ("KRP-02", "Kingsway South", "CON-003", 2),
    ("EFU-01", "Elmfield Library", "CON-004", 3),
    ("EFU-02", "Elmfield Halls", "CON-004", 3),
]

SHIFTS = [("Early", "06:00", "14:00"), ("Late", "14:00", "22:00")]

FIRST = ["Amara", "Ben", "Chloe", "Dev", "Ella", "Femi", "Grace", "Hassan", "Isla", "Jon",
         "Kemi", "Liam", "Maya", "Nate", "Olu", "Priya", "Quinn", "Rosa", "Sam", "Tara",
         "Uche", "Vik", "Wren", "Yusuf", "Zara"]
LAST = ["Adeyemi", "Brown", "Clarke", "Das", "Evans", "Fraser", "Green", "Hughes", "Iqbal",
        "Jones", "Khan", "Lewis", "Mensah", "Novak", "Okafor", "Patel", "Reid", "Singh",
        "Taylor", "Walsh", "Young"]


def daterange(a, b):
    d = a
    while d <= b:
        yield d
        d += timedelta(days=1)


def absence_rate(site_code, day):
    if site_code == "HPT-01" and day.month == 11:
        return 0.30  # the planted spike
    return 0.04


def messy_site(code, rng):
    variants = [code, code.lower().replace("-", " "), code + " ", code.replace("-", "").title()]
    return rng.choices(variants, weights=[70, 15, 10, 5])[0]


def messy_payroll(emp_num, rng):
    return rng.choice([str(emp_num), str(emp_num).zfill(3)])


def main(out_dir: Path, seed: int):
    rng = random.Random(seed)
    out_dir.mkdir(parents=True, exist_ok=True)

    # ---- People (HR) ----
    employees = []  # dicts
    n = 0
    for site_code, _, _, per_shift in SITES:
        # two shifts a day, seven days a week, each person works five days: barely enough staff
        headcount = round(per_shift * 2 * 7 / 5) + rng.randint(0, 1)
        for _ in range(headcount):
            n += 1
            rate = round(rng.uniform(12.75, 15.25), 2)
            employees.append({
                "num": n,
                "employee_id": f"EMP{n:04d}",
                "full_name": f"{rng.choice(FIRST)} {rng.choice(LAST)}",
                "home_site": site_code,
                "role": rng.choices(["Cleaning Operative", "Team Leader"], weights=[88, 12])[0],
                "hourly_rate": rate,
                "start_date": date(2026, 9, 1) - timedelta(days=rng.randint(30, 2000)),
                "rest_days": set(rng.sample(range(7), 2)),
            })

    with open(out_dir / "hr_employees.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["employee_id", "full_name", "job_title", "base_site", "hourly_rate", "start_date", "status"])
        for e in employees:
            rate = f"£{e['hourly_rate']:.2f}" if rng.random() < 0.3 else f"{e['hourly_rate']:.2f}"
            name = e["full_name"] + (" " if rng.random() < 0.2 else "")
            w.writerow([e["employee_id"], name, e["role"], e["home_site"], rate,
                        e["start_date"].strftime("%Y-%m-%d"), "Active"])

    # ---- Absence: decide per employee per day ----
    absent = set()  # (employee_id, date)
    absence_rows = []
    for e in employees:
        d = START
        while d <= END:
            if rng.random() < absence_rate(e["home_site"], d) / 3:  # spells average ~3 days
                length = rng.randint(1, 5)
                end = min(d + timedelta(days=length - 1), END)
                for x in daterange(d, end):
                    absent.add((e["employee_id"], x))
                absence_rows.append([e["employee_id"], d.isoformat(), end.isoformat(),
                                     rng.choice(["Sickness", "Sickness", "Sickness", "Family", "Unauthorised"])])
                d = end + timedelta(days=1)
            else:
                d += timedelta(days=1)

    with open(out_dir / "hr_absence.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["employee_id", "absence_start", "absence_end", "reason"])
        w.writerows(absence_rows)

    # ---- Scheduling + T&A ----
    by_site = {}
    for e in employees:
        by_site.setdefault(e["home_site"], []).append(e)

    shift_rows, clock_rows, agency_hours = [], [], {}
    sid = 0
    for d in daterange(START, END):
        for site_code, _, _, per_shift in SITES:
            working_today = set()
            for shift_name, s_start, s_end in SHIFTS:
                for _ in range(per_shift):
                    sid += 1
                    pool = [e for e in by_site[site_code]
                            if (e["employee_id"], d) not in absent
                            and d.weekday() not in e["rest_days"]
                            and e["employee_id"] not in working_today]
                    if pool:
                        e = rng.choice(pool)
                        working_today.add(e["employee_id"])
                        cover, assigned = "Direct", e["employee_id"]
                    else:
                        cover = "Agency" if rng.random() < 0.85 else "Unfilled"
                        assigned = ""
                    shift_rows.append([f"SH{sid:06d}", site_code, d.isoformat(), shift_name,
                                       s_start, s_end, assigned, cover])

                    if cover == "Agency":
                        wk = d - timedelta(days=d.weekday())
                        agency_hours[(site_code, wk)] = agency_hours.get((site_code, wk), 0) + 8
                    if cover == "Direct":
                        t_in = datetime.combine(d, datetime.strptime(s_start, "%H:%M").time())
                        t_in += timedelta(minutes=rng.randint(-10, 12))
                        t_out = t_in + timedelta(hours=8, minutes=rng.randint(-15, 25))
                        out_str = "" if rng.random() < 0.01 else t_out.strftime("%d/%m/%Y %H:%M")
                        row = [messy_payroll(e["num"], rng), e["full_name"].upper(),
                               messy_site(site_code, rng), t_in.strftime("%d/%m/%Y %H:%M"), out_str]
                        clock_rows.append(row)
                        if rng.random() < 0.005:
                            clock_rows.append(list(row))  # duplicate export row

    with open(out_dir / "sched_shifts.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["shift_id", "site_code", "shift_date", "shift_name", "start_time", "end_time",
                    "assigned_employee_id", "cover_type"])
        w.writerows(shift_rows)

    # A few clockings from people who have left and are no longer in the HR export
    for num in (901, 902, 903):
        for k in range(3):
            d = START + timedelta(days=rng.randint(0, 20))
            t_in = datetime.combine(d, datetime.strptime("06:00", "%H:%M").time())
            clock_rows.append([str(num), "LEAVER", "EFU-01", t_in.strftime("%d/%m/%Y %H:%M"),
                               (t_in + timedelta(hours=8)).strftime("%d/%m/%Y %H:%M")])

    rng.shuffle(clock_rows)
    with open(out_dir / "ta_clockings.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Payroll No", "Employee Name", "Site", "Clock In", "Clock Out"])
        w.writerows(clock_rows)

    # ---- Finance ----
    # Revenue and budget follow from what each contract's staffing should cost in a normal month.
    avg_rate = sum(e["hourly_rate"] for e in employees) / len(employees)
    with open(out_dir / "fin_contracts.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["contract_id", "client_name", "monthly_value_gbp", "monthly_labour_budget_gbp"])
        for cid, name, margin in CONTRACTS:
            staff = sum(s[3] for s in SITES if s[2] == cid)
            expected_labour = staff * len(SHIFTS) * 8 * 30.4 * avg_rate * 1.04  # a little agency allowed
            revenue = round(expected_labour / (1 - margin), -2)
            budget = round(expected_labour * 1.02, -2)
            w.writerow([cid, name, f"{revenue:.0f}", f"{budget:.0f}"])

    with open(out_dir / "fin_sites.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["site_code", "site_name", "contract_id"])
        w.writerows([s[:3] for s in SITES])

    inv = 0
    with open(out_dir / "fin_agency_invoices.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["invoice_no", "site_code", "week_commencing", "hours", "amount_gbp"])
        for (site_code, wk), hrs in sorted(agency_hours.items()):
            inv += 1
            w.writerow([f"AG-{inv:05d}", site_code, wk.isoformat(), hrs, f"{hrs * AGENCY_RATE:.2f}"])

    # The app writes a load report when it maps uploads; a direct run has nothing to report.
    with open(out_dir / "_load_report.csv", "w", newline="") as f:
        csv.writer(f).writerow(["source_system", "check_name", "issue_count", "total_records"])

    print(f"Wrote {len(employees)} employees, {len(shift_rows)} shifts, "
          f"{len(clock_rows)} clockings, {len(absence_rows)} absence spells, {inv} agency invoices to {out_dir}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "data" / "raw"))
    p.add_argument("--seed", type=int, default=42)
    a = p.parse_args()
    main(Path(a.out), a.seed)
