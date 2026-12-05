-- T&A clockings: drop duplicate export rows, fix site codes, parse UK timestamps,
-- and match the bare payroll number to the HR employee.
with deduped as (
    select distinct client_id, payroll_no, employee_name, site, clock_in, clock_out
    from {{ ref('bronze_ta_clockings') }}
),
cleaned as (
    select
        client_id,
        try_cast(payroll_no as int)                                         as employee_num,
        regexp_replace(upper(site), '[^A-Z0-9]', '', 'g')                   as site_compact,
        strptime(clock_in, '%d/%m/%Y %H:%M')                                as clock_in_at,
        try_strptime(nullif(trim(clock_out), ''), '%d/%m/%Y %H:%M')         as clock_out_at
    from deduped
)
select
    md5(concat_ws('|', c.client_id, c.employee_num, c.clock_in_at))         as clocking_id,
    c.client_id,
    e.employee_id,
    left(c.site_compact, 3) || '-' || substr(c.site_compact, 4)             as site_code,
    cast(c.clock_in_at as date)                                             as work_date,
    c.clock_in_at,
    c.clock_out_at,
    c.clock_out_at is null                                                  as is_missing_clock_out,
    e.employee_id is null                                                   as is_unmatched_employee,
    coalesce(date_diff('minute', c.clock_in_at, c.clock_out_at) / 60.0, 8.0) as hours_paid,
    e.hourly_rate
from cleaned c
left join {{ ref('silver_employees') }} e
    on e.employee_num = c.employee_num and e.client_id = c.client_id
