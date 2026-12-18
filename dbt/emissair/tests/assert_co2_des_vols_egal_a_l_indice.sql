{{ config(severity = "warn") }}

-- Avertissement seulement : un ecart se signale sans bloquer la collecte.
-- La table par vol et l'indice carbone partent du meme calcul : leurs totaux
-- doivent concorder, a l'arrondi pres. Un ecart voudrait dire qu'une jointure
-- perd ou double des vols d'un cote.
with par_vol as (
    select coalesce(sum(co2_kg), 0) / 1000 as tonnes from {{ ref('fct_vols_co2') }}
),

indice as (
    select coalesce(sum(co2_tonnes), 0) as tonnes from {{ ref('fct_efficacite_compagnies') }}
)

select par_vol.tonnes, indice.tonnes
from par_vol, indice
where abs(par_vol.tonnes - indice.tonnes) > 0.001 * greatest(indice.tonnes, 1)
