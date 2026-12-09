-- A warning, not a failure: a labour margin outside -50%..90% often means a broken join, but it can also
-- be real (for example only part of a month's timesheets uploaded). Months with no labour are left out.
{{ config(severity = 'warn') }}
select * from {{ ref('gold_contract_month') }}
where total_labour_gbp > 0 and labour_margin_pct not between -50 and 90
