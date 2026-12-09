-- One row per employee. employee_key matches Time & Attendance (T&A) references exactly; employee_num matches on the digits
-- (so T&A's "7" or "007" still finds HR's "EMP0007").
select distinct on (upper(trim(e.employee_id)))
    e.client_id,
    trim(e.employee_id)                                                as employee_id,
    upper(trim(e.employee_id))                                         as employee_key,
    try_cast(nullif(regexp_replace(e.employee_id, '[^0-9]', '', 'g'), '') as bigint) as employee_num,
    trim(e.full_name)                                                  as full_name,
    trim(e.job_title)                                                  as job_title,
    s.site_code                                                        as home_site_code,
    try_cast(replace(trim(e.hourly_rate), '£', '') as decimal(8, 2))   as hourly_rate,
    try_cast(nullif(e.start_date, '') as date)                         as start_date,
    e.status
from {{ ref('bronze_hr_employees') }} e
left join {{ ref('silver_sites') }} s on s.site_key = {{ site_key('e.base_site') }}
where trim(coalesce(e.employee_id, '')) <> ''
order by upper(trim(e.employee_id))
