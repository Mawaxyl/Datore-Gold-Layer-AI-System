-- Note: DuckDB's normalize_names renames reserved words when landing bronze (hours -> _hours).
select
    client_id,
    invoice_no,
    upper(trim(site_code))                     as site_code,
    cast(week_commencing as date)              as week_commencing,
    cast(b._hours as decimal(8, 2))             as hours,
    cast(b.amount_gbp as decimal(12, 2))       as amount_gbp
from {{ ref('bronze_fin_agency_invoices') }} b
