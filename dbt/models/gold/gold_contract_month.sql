-- The standard Datore contract view: revenue, labour and margin per contract per month.
-- Same columns for every client. Definitions live in the metric_definitions seed.
with months as (
    -- every month with work recorded, from Time & Attendance (T&A) or Scheduling, whichever the client has sent
    select distinct client_id, date_trunc('month', work_date) as month from {{ ref('silver_clockings') }}
    union
    select distinct client_id, date_trunc('month', shift_date) from {{ ref('silver_shifts') }}
),
direct as (
    select c.client_id, s.contract_id, date_trunc('month', c.work_date) as month,
           sum(c.hours_paid * c.hourly_rate) as direct_labour_gbp,
           sum(c.hours_paid)                 as direct_hours
    from {{ ref('silver_clockings') }} c
    join {{ ref('silver_sites') }} s on s.site_code = c.site_code and s.client_id = c.client_id
    group by all
),
agency as (
    select a.client_id, s.contract_id, date_trunc('month', a.week_commencing) as month,
           sum(a.amount_gbp) as agency_labour_gbp,
           sum(a.hours)      as agency_hours
    from {{ ref('silver_agency_invoices') }} a
    join {{ ref('silver_sites') }} s on s.site_code = a.site_code and s.client_id = a.client_id
    group by all
),
base as (
    select
        k.client_id, k.contract_id, k.client_name, m.month,
        k.monthly_value_gbp                                     as revenue_gbp,
        k.monthly_labour_budget_gbp                             as labour_budget_gbp,
        coalesce(d.direct_labour_gbp, 0)                        as direct_labour_gbp,
        coalesce(a.agency_labour_gbp, 0)                        as agency_labour_gbp,
        coalesce(d.direct_hours, 0)                             as direct_hours,
        coalesce(a.agency_hours, 0)                             as agency_hours
    from {{ ref('silver_contracts') }} k
    join months m on m.client_id = k.client_id
    left join direct d on d.client_id = k.client_id and d.contract_id = k.contract_id and d.month = m.month
    left join agency a on a.client_id = k.client_id and a.contract_id = k.contract_id and a.month = m.month
)
select
    client_id, contract_id, client_name, cast(month as date) as month,
    revenue_gbp, labour_budget_gbp,
    round(direct_labour_gbp, 2)                                              as direct_labour_gbp,
    round(agency_labour_gbp, 2)                                              as agency_labour_gbp,
    round(direct_labour_gbp + agency_labour_gbp, 2)                          as total_labour_gbp,
    round(labour_budget_gbp - (direct_labour_gbp + agency_labour_gbp), 2)    as budget_variance_gbp,
    round(100 * (revenue_gbp - direct_labour_gbp - agency_labour_gbp) / nullif(revenue_gbp, 0), 1) as labour_margin_pct,
    round(100 * agency_hours / nullif(direct_hours + agency_hours, 0), 1)    as agency_hours_pct
from base
