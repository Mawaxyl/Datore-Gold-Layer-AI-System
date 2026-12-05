select
    client_id,
    shift_id,
    upper(trim(site_code))                                as site_code,
    cast(shift_date as date)                              as shift_date,
    shift_name,
    nullif(trim(assigned_employee_id), '')                as employee_id,
    cover_type,
    date_diff('minute', cast(start_time as time), cast(end_time as time)) / 60.0 as scheduled_hours
from {{ ref('bronze_sched_shifts') }}
