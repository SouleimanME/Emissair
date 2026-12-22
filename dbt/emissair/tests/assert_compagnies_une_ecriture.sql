-- Une compagnie ne s'ecrit que d'une facon : deux majuscules differentes en
-- feraient deux lignes dans chaque classement.
select lower(airline_name) as compagnie, count(distinct airline_name) as ecritures
from {{ ref('dim_aircraft') }}
where airline_name is not null
group by 1
having count(distinct airline_name) > 1
