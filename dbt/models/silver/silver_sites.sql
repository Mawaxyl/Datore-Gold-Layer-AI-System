select distinct on (site_key)
    client_id,
    upper(trim(site_code))                 as site_code,
    {{ site_key('site_code') }}            as site_key,
    coalesce(nullif(trim(site_name), ''), upper(trim(site_code))) as site_name,
    trim(contract_id)                      as contract_id
from {{ ref('bronze_fin_sites') }}
where trim(coalesce(site_code, '')) <> ''
order by site_key
