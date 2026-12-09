select
    b.client_id,
    b.shift_id,
    s.site_code,
    b.site_code                                           as site_raw,
    cast(b.shift_date as date)                            as shift_date,
    b.shift_name,
    nullif(trim(b.assigned_employee_id), '')              as employee_id,
    b.cover_type,
    (case when cast(b.end_time as time) > cast(b.start_time as time)
          then date_diff('minute', cast(b.start_time as time), cast(b.end_time as time))
          else 1440 + date_diff('minute', cast(b.start_time as time), cast(b.end_time as time)) end) / 60.0
                                                          as scheduled_hours
from {{ ref('bronze_sched_shifts') }} b
left join {{ ref('silver_sites') }} s on s.site_key = {{ site_key('b.site_code') }}
