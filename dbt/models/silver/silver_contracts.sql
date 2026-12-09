select distinct on (trim(contract_id))
    client_id,
    trim(contract_id)                                          as contract_id,
    coalesce(nullif(trim(client_name), ''), trim(contract_id)) as client_name,
    try_cast(monthly_value_gbp as decimal(12, 2))              as monthly_value_gbp,
    try_cast(nullif(monthly_labour_budget_gbp, '') as decimal(12, 2)) as monthly_labour_budget_gbp
from {{ ref('bronze_fin_contracts') }}
where trim(coalesce(contract_id, '')) <> ''
order by trim(contract_id)
