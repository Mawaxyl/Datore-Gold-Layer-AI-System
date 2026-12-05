select
    client_id,
    trim(contract_id)                                    as contract_id,
    trim(client_name)                                    as client_name,
    cast(monthly_value_gbp as decimal(12, 2))            as monthly_value_gbp,
    cast(monthly_labour_budget_gbp as decimal(12, 2))    as monthly_labour_budget_gbp
from {{ ref('bronze_fin_contracts') }}
