-- HR gives absence as spells (start to end). Expand to one row per person per day.
with spells as (
    select client_id, trim(employee_id) as employee_id,
           cast(absence_start as date) as absence_start, cast(absence_end as date) as absence_end, reason
    from {{ ref('bronze_hr_absence') }}
)
select s.client_id, s.employee_id, cast(d.day as date) as absence_date, s.reason
from spells s,
     lateral (select unnest(generate_series(s.absence_start, s.absence_end, interval 1 day)) as day) d
