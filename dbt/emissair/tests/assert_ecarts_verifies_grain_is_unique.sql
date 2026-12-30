-- Un aeroport, un jour inhabituel : un seul verdict. Une fermeture saisie deux
-- fois dans le seed doublerait la ligne, et l'aeroport sur la page.
select airport_id, jour, count(*) as lignes
from {{ ref('fct_ecarts_verifies') }}
group by airport_id, jour
having count(*) > 1
