-- Workforce view per site per month: cover, agency use and absence.
with shifts as (
    select client_id, site_code, date_trunc('month', shift_date) as month,
           count(*)                                         as shifts_scheduled,
           count(*) filter (where cover_type = 'Direct')    as shifts_direct,
           count(*) filter (where cover_type = 'Agency')    as shifts_agency,
           count(*) filter (where cover_type = 'Unfilled')  as shifts_unfilled
    from {{ ref('silver_shifts') }}
    where site_code is not null
    group by all
),
headcount as (
    select client_id, home_site_code as site_code, count(*) as headcount
    from {{ ref('silver_employees') }} group by all
),
absence as (
    select a.client_id, e.home_site_code as site_code, date_trunc('month', a.absence_date) as month,
           count(*) as absence_days
    from {{ ref('silver_absence_days') }} a
    join {{ ref('silver_employees') }} e on e.employee_id = a.employee_id and e.client_id = a.client_id
    group by all
)
select
    s.client_id, s.site_code, si.site_name, si.contract_id, cast(s.month as date) as month,
    s.shifts_scheduled, s.shifts_direct, s.shifts_agency, s.shifts_unfilled,
    round(100.0 * (s.shifts_direct + s.shifts_agency) / s.shifts_scheduled, 1)  as fill_rate_pct,
    round(100.0 * s.shifts_agency / s.shifts_scheduled, 1)                      as agency_shift_pct,
    h.headcount,
    coalesce(a.absence_days, 0)                                                 as absence_days,
    round(100.0 * coalesce(a.absence_days, 0)
          / nullif(h.headcount * day(last_day(s.month)) * 5.0 / 7, 0), 1)      as absence_rate_pct
from shifts s
join {{ ref('silver_sites') }} si on si.site_code = s.site_code and si.client_id = s.client_id
left join headcount h on h.site_code = s.site_code and h.client_id = s.client_id
left join absence a on a.site_code = s.site_code and a.month = s.month and a.client_id = s.client_id
