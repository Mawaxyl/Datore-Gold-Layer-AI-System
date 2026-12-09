-- Note: DuckDB's normalize_names renames reserved words when landing bronze (hours -> _hours).
select
    b.client_id,
    b.invoice_no,
    s.site_code,
    b.site_code                                as site_raw,
    cast(b.week_commencing as date)            as week_commencing,
    try_cast(b._hours as decimal(8, 2))        as hours,
    cast(b.amount_gbp as decimal(12, 2))       as amount_gbp
from {{ ref('bronze_fin_agency_invoices') }} b
left join {{ ref('silver_sites') }} s on s.site_key = {{ site_key('b.site_code') }}
