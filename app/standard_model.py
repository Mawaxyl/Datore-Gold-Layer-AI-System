"""The standard Datore model: what the gold layer needs, whatever shape a client's exports arrive in.

Every uploaded file is kept exactly as it arrived (bronze). Each file is then mapped onto one of the
standard datasets below, column by column; the mapping is the only client-specific part. Once mapped,
every client goes through the same cleaning (silver) and lands in the same gold tables.

Gold builds from whatever datasets a client has sent. The MINIMUM datasets together give the full contract
overview (revenue, labour cost, margin); each of the others unlocks more.
"""

DATASETS = {
    "employees": {
        "label": "People (HR): employees",
        "source": "People (HR)",
        "unlocks": "Headcount, active and leavers, roles by site; with pay rates, labour cost",
        "fields": {
            "employee_id": {"label": "Employee ID / payroll number", "required": True,
                            "synonyms": ["employee id", "employee number", "employee no", "emp id", "emp no",
                                         "staff id", "staff number", "staff no", "payroll id", "payroll number",
                                         "payroll no", "person id", "worker id", "id", "user id", "user number", "user no"]},
            "full_name": {"label": "Name", "required": False,
                          "synonyms": ["full name", "name", "employee name", "staff name", "display name"]},
            "job_title": {"label": "Job title / role", "required": False,
                          "synonyms": ["job title", "role", "position", "job", "grade"]},
            "base_site": {"label": "Home site", "required": False,
                          "synonyms": ["base site", "home site", "site", "site code", "location", "primary site", "branch"]},
            "hourly_rate": {"label": "Hourly pay rate (£)", "required": False,
                            "synonyms": ["hourly rate", "rate", "pay rate", "hourly pay", "rate per hour", "base rate", "wage rate"]},
            "start_date": {"label": "Start date", "required": False,
                           "synonyms": ["start date", "date started", "joined", "hire date", "employment start"]},
            "status": {"label": "Status (active, leaver…)", "required": False,
                       "synonyms": ["status", "employment status", "active", "is active", "enabled", "user status",
                                    "account status", "employee status"]},
        },
    },
    "clockings": {
        "label": "Time & Attendance (T&A): clockings",
        "source": "Time & Attendance (T&A)",
        "unlocks": "Hours actually worked and direct labour cost",
        "fields": {
            "employee_ref": {"label": "Employee ID / payroll number", "required": True,
                             "synonyms": ["payroll no", "payroll number", "employee id", "employee number", "emp no",
                                          "staff id", "staff number", "badge", "badge no", "person id", "worker id"]},
            "employee_name": {"label": "Name", "required": False,
                              "synonyms": ["employee name", "name", "staff name", "full name"]},
            "site": {"label": "Site", "required": True,
                     "synonyms": ["site", "site code", "location", "site name", "building", "contract site"]},
            "work_date": {"label": "Date (if separate from the clock times)", "required": False,
                          "synonyms": ["date", "work date", "shift date", "clock date", "day"]},
            "clock_in": {"label": "Clock in", "required": True,
                         "synonyms": ["clock in", "time in", "in", "start", "start time", "clocked in", "punch in"]},
            "clock_out": {"label": "Clock out", "required": False,
                          "synonyms": ["clock out", "time out", "out", "end", "end time", "finish", "clocked out", "punch out"]},
        },
    },
    "sites": {
        "label": "Finance: sites and contracts link",
        "source": "Finance",
        "unlocks": "Links every site to its contract (needed for any contract figure)",
        "fields": {
            "site_code": {"label": "Site code", "required": True,
                          "synonyms": ["site code", "site", "site id", "location code", "building code"]},
            "site_name": {"label": "Site name", "required": False,
                          "synonyms": ["site name", "location name", "building name", "name"]},
            "contract_id": {"label": "Contract ID", "required": True,
                            "synonyms": ["contract id", "contract", "contract code", "contract number", "contract no", "account"]},
        },
    },
    "contracts": {
        "label": "Finance: contracts",
        "source": "Finance",
        "unlocks": "Revenue, labour margin and budget variance per contract",
        "fields": {
            "contract_id": {"label": "Contract ID", "required": True,
                            "synonyms": ["contract id", "contract", "contract code", "contract number", "contract no", "account"]},
            "client_name": {"label": "End client name", "required": False,
                            "synonyms": ["client name", "client", "customer", "customer name", "account name", "contract name"]},
            "monthly_value_gbp": {"label": "Monthly contract value (£)", "required": True,
                                  "synonyms": ["monthly value gbp", "monthly value", "monthly revenue", "revenue",
                                               "contract value", "monthly fee", "value"]},
            "monthly_labour_budget_gbp": {"label": "Monthly labour budget (£)", "required": False,
                                          "synonyms": ["monthly labour budget gbp", "labour budget", "monthly labour budget",
                                                       "budget", "labor budget", "wage budget"]},
        },
    },
    "shifts": {
        "label": "Scheduling: shifts",
        "source": "Scheduling",
        "unlocks": "Shift cover, fill rate and agency share of shifts",
        "fields": {
            "shift_id": {"label": "Shift ID", "required": False, "synonyms": ["shift id", "shift ref", "id"]},
            "site_code": {"label": "Site", "required": True, "synonyms": ["site code", "site", "location"]},
            "shift_date": {"label": "Shift date", "required": True, "synonyms": ["shift date", "date", "day"]},
            "shift_name": {"label": "Shift name", "required": False, "synonyms": ["shift name", "shift", "shift type"]},
            "start_time": {"label": "Start time", "required": True, "synonyms": ["start time", "start", "from"]},
            "end_time": {"label": "End time", "required": True, "synonyms": ["end time", "end", "finish", "to"]},
            "assigned_employee_id": {"label": "Assigned employee", "required": False,
                                     "synonyms": ["assigned employee id", "employee id", "assigned to", "employee", "staff id"]},
            "cover_type": {"label": "Cover type (direct, agency, unfilled)", "required": False,
                           "synonyms": ["cover type", "cover", "status", "fill status", "type"]},
        },
    },
    "absence": {
        "label": "People (HR): absence",
        "source": "People (HR)",
        "unlocks": "Absence rate by site",
        "fields": {
            "employee_id": {"label": "Employee ID / payroll number", "required": True,
                            "synonyms": ["employee id", "employee number", "payroll no", "staff id", "emp no"]},
            "absence_start": {"label": "First day absent", "required": True,
                              "synonyms": ["absence start", "start date", "from", "date from", "start", "date"]},
            "absence_end": {"label": "Last day absent", "required": False,
                            "synonyms": ["absence end", "end date", "to", "date to", "end", "return date"]},
            "reason": {"label": "Reason", "required": False, "synonyms": ["reason", "absence reason", "type", "absence type"]},
        },
    },
    "agency_invoices": {
        "label": "Finance: agency invoices",
        "source": "Finance",
        "unlocks": "Agency spend per contract",
        "fields": {
            "invoice_no": {"label": "Invoice number", "required": False,
                           "synonyms": ["invoice no", "invoice number", "invoice", "ref", "reference"]},
            "site_code": {"label": "Site", "required": True, "synonyms": ["site code", "site", "location"]},
            "week_commencing": {"label": "Week commencing / date", "required": True,
                                "synonyms": ["week commencing", "week starting", "w/c", "date", "invoice date", "week"]},
            "hours": {"label": "Hours", "required": False, "synonyms": ["hours", "total hours", "qty", "quantity"]},
            "amount_gbp": {"label": "Amount (£, before VAT)", "required": True,
                           "synonyms": ["amount gbp", "amount", "net", "net amount", "total", "value", "cost"]},
        },
    },
}

# Gold needs these four; the rest add metrics.
MINIMUM = ["employees", "clockings", "sites", "contracts"]
ORDER = ["clockings", "employees", "absence", "contracts", "sites", "agency_invoices", "shifts"]   # Time & Attendance, People, Finance, Scheduling

# The standard files the cleaning layer (dbt) reads, one per dataset, with the column names it expects.
STANDARD_FILES = {
    "clockings": ("ta_clockings.csv", ["Payroll No", "Employee Name", "Site", "Clock In", "Clock Out"]),
    "employees": ("hr_employees.csv", ["employee_id", "full_name", "job_title", "base_site", "hourly_rate", "start_date", "status"]),
    "absence": ("hr_absence.csv", ["employee_id", "absence_start", "absence_end", "reason"]),
    "contracts": ("fin_contracts.csv", ["contract_id", "client_name", "monthly_value_gbp", "monthly_labour_budget_gbp"]),
    "sites": ("fin_sites.csv", ["site_code", "site_name", "contract_id"]),
    "agency_invoices": ("fin_agency_invoices.csv", ["invoice_no", "site_code", "week_commencing", "hours", "amount_gbp"]),
    "shifts": ("sched_shifts.csv", ["shift_id", "site_code", "shift_date", "shift_name", "start_time", "end_time",
                                    "assigned_employee_id", "cover_type"]),
}


def required_fields(dataset):
    return [f for f, spec in DATASETS[dataset]["fields"].items() if spec["required"]]
