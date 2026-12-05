-- Data health score per check, shown to the client in the portal.
select
    client_id, source_system, check_name, issue_count, total_records,
    round(100.0 * (1 - issue_count::double / nullif(total_records, 0)), 1) as health_pct
from {{ ref('silver_data_quality') }}
