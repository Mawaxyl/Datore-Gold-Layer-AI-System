-- One row per person per day absent, with the person's home site.
select a.client_id, a.employee_id, a.absence_date, cast(date_trunc('month', a.absence_date) as date) as month,
       nullif(a.reason, '') as reason, e.home_site_code as site_code
from {{ ref('silver_absence_days') }} a
left join {{ ref('silver_employees') }} e on upper(trim(e.employee_id)) = upper(trim(a.employee_id))
