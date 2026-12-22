-- ATR est un nom entier, jamais trois lettres prises dans « Patrick ».
select aircraft_icao24, manufacturer, manufacturer_group
from {{ ref('dim_aircraft') }}
where (manufacturer_group = 'ATR' and manufacturer ilike '%patri%')
   or (manufacturer_group <> 'ATR' and manufacturer ilike 'avions de transport regional%')
