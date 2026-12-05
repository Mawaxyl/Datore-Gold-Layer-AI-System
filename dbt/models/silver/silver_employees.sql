-- One row per employee, typed and cleaned. employee_num is the bare number T&A uses.
select
    client_id,
    trim(employee_id)                                            as employee_id,
    cast(regexp_replace(employee_id, '[^0-9]', '', 'g') as int)  as employee_num,
    trim(full_name)                                              as full_name,
    trim(job_title)                                              as job_title,
    upper(trim(base_site))                                       as home_site_code,
    cast(replace(trim(hourly_rate), '£', '') as decimal(8, 2))   as hourly_rate,
    cast(start_date as date)                                     as start_date,
    status
from {{ ref('bronze_hr_employees') }}
