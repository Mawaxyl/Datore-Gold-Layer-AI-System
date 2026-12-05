-- A labour margin outside -50%..90% almost always means a broken join, not a real business.
select * from {{ ref('gold_contract_month') }}
where labour_margin_pct not between -50 and 90
