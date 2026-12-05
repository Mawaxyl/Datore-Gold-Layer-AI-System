select client_id, upper(trim(site_code)) as site_code, trim(site_name) as site_name, trim(contract_id) as contract_id
from {{ ref('bronze_fin_sites') }}
