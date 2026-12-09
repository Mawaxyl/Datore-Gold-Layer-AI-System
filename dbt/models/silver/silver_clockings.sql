-- Time & Attendance (T&A) clockings: drop duplicate export rows, parse UK timestamps, match each site to the site list
-- and each person to HR (exact reference first, then by number).
with deduped as (
    select distinct client_id, payroll_no, employee_name, site, clock_in, clock_out
    from {{ ref('bronze_ta_clockings') }}
),
cleaned as (
    select
        client_id,
        upper(trim(payroll_no))                                             as employee_ref,
        try_cast(nullif(regexp_replace(payroll_no, '[^0-9]', '', 'g'), '') as bigint) as employee_num,
        site                                                                as site_raw,
        {{ site_key('site') }}                                              as site_key,
        strptime(clock_in, '%d/%m/%Y %H:%M')                                as clock_in_at,
        try_strptime(nullif(trim(clock_out), ''), '%d/%m/%Y %H:%M')         as clock_out_at
    from deduped
)
select
    md5(concat_ws('|', c.client_id, c.employee_ref, c.clock_in_at, c.site_key)) as clocking_id,
    c.client_id,
    coalesce(e1.employee_id, e2.employee_id)                                as employee_id,
    s.site_code,
    c.site_raw,
    cast(c.clock_in_at as date)                                             as work_date,
    c.clock_in_at,
    c.clock_out_at,
    c.clock_out_at is null                                                  as is_missing_clock_out,
    coalesce(e1.employee_id, e2.employee_id) is null                        as is_unmatched_employee,
    s.site_code is null                                                     as is_unknown_site,
    coalesce(date_diff('minute', c.clock_in_at, c.clock_out_at) / 60.0, 8.0) as hours_paid,
    coalesce(e1.hourly_rate, e2.hourly_rate)                                as hourly_rate
from cleaned c
left join {{ ref('silver_employees') }} e1 on e1.employee_key = c.employee_ref
left join {{ ref('silver_employees') }} e2 on e1.employee_id is null and e2.employee_num = c.employee_num
left join {{ ref('silver_sites') }} s on s.site_key = c.site_key
