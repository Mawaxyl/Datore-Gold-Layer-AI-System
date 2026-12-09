-- What the cleaning found and fixed. Feeds the client's data health score.
-- Checks on an empty dataset are left out, so a client who has not sent that system yet is not marked down.
with checks as (
    select 'Time & Attendance (T&A)' as source_system, 'Duplicate export rows removed' as check_name,
           (select count(*) from {{ ref('bronze_ta_clockings') }}) - (select count(*) from {{ ref('silver_clockings') }}) as issue_count,
           (select count(*) from {{ ref('bronze_ta_clockings') }}) as total_records
    union all
    select 'Time & Attendance (T&A)', 'Missing clock-out (8 hours assumed)', count(*) filter (where is_missing_clock_out), count(*)
    from {{ ref('silver_clockings') }}
    union all
    select 'Time & Attendance (T&A)', 'Clockings not matched to an employee', count(*) filter (where is_unmatched_employee), count(*)
    from {{ ref('silver_clockings') }}
    union all
    select 'Time & Attendance (T&A)', 'Clockings at sites not in the site list', count(*) filter (where is_unknown_site), count(*)
    from {{ ref('silver_clockings') }}
    union all
    select 'Time & Attendance (T&A)', 'Site written differently, matched to the site list',
           count(*) filter (where site_code is not null and upper(trim(site_raw)) <> site_code), count(*)
    from {{ ref('silver_clockings') }}
    union all
    select 'People (HR)', 'Employees without a known home site', count(*) filter (where home_site_code is null), count(*)
    from {{ ref('silver_employees') }}
    union all
    select 'Scheduling', 'Shifts left unfilled', count(*) filter (where cover_type = 'Unfilled'), count(*)
    from {{ ref('silver_shifts') }}
    union all
    select 'Finance', 'Agency invoices for sites not in the site list', count(*) filter (where site_code is null), count(*)
    from {{ ref('silver_agency_invoices') }}
    union all
    select source_system, check_name, cast(issue_count as bigint), cast(total_records as bigint)
    from {{ ref('bronze_load_report') }}
)
select '{{ var("client_id") }}' as client_id, * from checks where total_records > 0
