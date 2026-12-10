-- One row per employee, for headcount questions. Names are left out on purpose: the AI only needs
-- the ID, and personal data stays in silver.
select
    e.client_id,
    e.employee_id,
    nullif(e.job_title, '')                                         as job_title,
    e.home_site_code                                                as site_code,
    s.site_name,
    e.hourly_rate,
    e.start_date,
    nullif(trim(e.status), '')                                      as status_as_sent,
    case
        when regexp_matches(lower(trim(coalesce(e.status, ''))),
             '^(in ?active|leaver|left|terminated|resigned|dismissed|disabled|suspended|archived|deleted|former|ex[- ]?employee|no|n|false|0)$')
             or regexp_matches(lower(coalesce(e.status, '')), 'inactive|leaver|terminated|disabled')
            then 'Inactive'
        when regexp_matches(lower(trim(coalesce(e.status, ''))),
             '^(active|current|employed|live|enabled|yes|y|true|1|in post|working)$')
            then 'Active'
        when trim(coalesce(e.status, '')) = '' then 'Not stated'
        else 'Other'
    end                                                             as status_group
from {{ ref('silver_employees') }} e
left join {{ ref('silver_sites') }} s on s.site_code = e.home_site_code
