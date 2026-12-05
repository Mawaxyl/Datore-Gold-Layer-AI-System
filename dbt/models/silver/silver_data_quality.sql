-- What the silver layer found and fixed. Feeds the client's data health score.
select '{{ var("client_id") }}' as client_id, 'T&A' as source_system, 'Duplicate export rows removed' as check_name,
       (select count(*) from {{ ref('bronze_ta_clockings') }}) - (select count(*) from {{ ref('silver_clockings') }}) as issue_count,
       (select count(*) from {{ ref('bronze_ta_clockings') }}) as total_records
union all
select '{{ var("client_id") }}', 'T&A', 'Missing clock-out (8 hours assumed)',
       count(*) filter (where is_missing_clock_out), count(*) from {{ ref('silver_clockings') }}
union all
select '{{ var("client_id") }}', 'T&A', 'Clockings not matched to an HR employee',
       count(*) filter (where is_unmatched_employee), count(*) from {{ ref('silver_clockings') }}
union all
select '{{ var("client_id") }}', 'T&A', 'Site code needed fixing',
       count(*) filter (where upper(trim(site)) not in (select site_code from {{ ref('silver_sites') }})), count(*)
from {{ ref('bronze_ta_clockings') }}
union all
select '{{ var("client_id") }}', 'People (HR)', 'Hourly rate stored as text with £',
       count(*) filter (where hourly_rate like '£%'), count(*) from {{ ref('bronze_hr_employees') }}
union all
select '{{ var("client_id") }}', 'Scheduling', 'Shifts left unfilled',
       count(*) filter (where cover_type = 'Unfilled'), count(*) from {{ ref('silver_shifts') }}
