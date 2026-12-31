{{
    config(
        materialized = "table"
    )
}}

/*
    Un ecart a la normale vient-il des avions, ou des antennes ?
    Grain : un aeroport, un jour inhabituel recent (`est_inhabituel` de
    fct_airport_daily_deviation, sur les derniers `ecart_verif_jours` jours).

    LA QUESTION. « Tianjin, 97 % d'avions en moins » : le recepteur voisin
    s'est peut-etre tu. « Dublin, 95 % de moins » le 25 decembre : l'aeroport ferme ce
    jour-la. Vus de l'aeroport, les deux se ressemblent : plus personne pres
    du sol. La page affichait les deux comme des faits.

    LE SIGNAL. Les vols de l'aeroport, suivis LOIN de lui : a plus de
    `ecart_loin_km` km, la ou son antenne ne porte pas (l'horizon radio d'un
    avion en croisiere est a 450 km environ).

      Une BAISSE suit les habitues : les indicatifs vus pres de la piste au
      moins deux jours dans les 28 precedents, compares a leur mediane.
        * L'aeroport ferme : ses vols n'existent plus, ils manquent partout.
        * L'antenne se tait : ses vols continuent, on les voit ailleurs.

      Une HAUSSE suit les vols presents ce jour-la : volaient-ils deja ?
        * Des vols en plus : ils n'existaient pas avant.
        * Une antenne de plus : ils volaient deja, sans etre vus au sol.
      Les habitues ne verraient pas les vols nouveaux. Et comme ces vols sont
      choisis parce qu'ils volent ce jour-la, on les compare au meme jour des
      semaines precedentes, sinon les vols hebdomadaires gonflent l'ecart.

    ESSAYE SUR SEPTEMBRE 2026. Hanoi et Reno tombaient a zero, avec des vols
    a 1,06 et 0,94 fois leur normale : une antenne de moins. Heathrow passait
    de 4 a 17 avions, avec des vols a 0,97 : une antenne de plus. Sur 26
    aeroports sans ecart, la mesure des hausses donne 1,11 en mediane et 1,34
    au plus : une hausse n'est confirmee qu'a partir de 1,5.

    LE VERDICT.
      confirme     : les vols bougent dans le meme sens, d'au moins la moitie
                     de l'ecart (et de 50 % pour une hausse) ; ou l'aeroport ferme ce jour-la, chaque annee
                     (seed fermetures_connues).
      antenne      : les vols bougent de moins d'un quart de l'ecart. Une hausse
                     de moins de 50 % reste « incertain » : des avions
                     retenus au sol la produisent sans un vol de plus.
      incertain    : entre les deux.
      inverifiable : trop peu de vols suivis au loin (aviation legere, region
                     mal couverte). Mieux vaut le dire que trancher.

    LIMITE. Si toutes les antennes d'un pays se taisent ensemble, ses vols
    interieurs manquent aussi partout, et l'ecart parait confirme.

    POURQUOI SI PEU DE JOURS. La page montre une semaine, le Journal rattrape
    sept jours. Reverifier tout l'historique chaque heure ne servirait a rien.
*/

{% set loin_km = var('ecart_loin_km', 500) %}

with ecarts as (

    select
        deviation.airport_id, deviation.airport_icao_code, deviation.jour,
        deviation.ecart_relatif, deviation.latitude, deviation.longitude
    from {{ ref('fct_airport_daily_deviation') }} as deviation
    where deviation.est_inhabituel
      and deviation.jour > (
          select max(jour) - {{ var('ecart_verif_jours', 10) }}
          from {{ ref('fct_airport_daily_deviation') }}
      )

),

suivis as (

    select ecarts.airport_id, ecarts.jour, trim(proximite.callsign) as callsign
    from ecarts
    inner join {{ ref('int_positions_near_airports') }} as proximite
        on proximite.airport_id = ecarts.airport_id
       and case
               when ecarts.ecart_relatif < 0
                   then proximite.ingest_date between ecarts.jour - 28 and ecarts.jour - 1
               else proximite.ingest_date = ecarts.jour
           end
    -- Pres du sol : un avion qui survole l'aeroport n'y a rien a faire.
    where (proximite.is_on_ground or proximite.barometric_altitude_m < 3000)
      and trim(proximite.callsign) <> ''
    group by ecarts.airport_id, ecarts.jour, ecarts.ecart_relatif, trim(proximite.callsign)
    having ecarts.ecart_relatif >= 0 or count(distinct proximite.ingest_date) >= 2

),

positions as (

    select trim(callsign) as callsign, ingest_date, latitude, longitude
    from {{ ref('fct_aircraft_positions') }}
    where ingestion_region = 'world'
      and ingest_date >= (select min(jour) - 28 from ecarts)
      and trim(callsign) in (select callsign from suivis)

),

au_loin as (

    select ecarts.airport_id, ecarts.jour, positions.ingest_date, count(*) as vues
    from ecarts
    inner join suivis using (airport_id, jour)
    inner join positions
        on positions.callsign = suivis.callsign
       and positions.ingest_date between ecarts.jour - 28 and ecarts.jour
    where {{ haversine_km(
        'positions.latitude', 'positions.longitude',
        'ecarts.latitude', 'ecarts.longitude'
    ) }} > {{ loin_km }}
    group by ecarts.airport_id, ecarts.jour, positions.ingest_date

),

releves as (

    select ingest_date, count(distinct snapshot_at) as releves
    from {{ ref('fct_aircraft_positions') }}
    where ingestion_region = 'world'
      and ingest_date >= (select min(jour) - 28 from ecarts)
    group by ingest_date
    having count(distinct snapshot_at) >= {{ var('ecart_releves_min', 12) }}

),

-- Un jour sans aucun de ces vols compte pour zero : c'est le cas le plus parlant.
par_jour as (

    select
        ecarts.airport_id, ecarts.jour, releves.ingest_date,
        ecarts.ecart_relatif < 0
            or (ecarts.jour - releves.ingest_date) % 7 = 0     as sert_de_normale,
        coalesce(au_loin.vues, 0)::double / releves.releves    as vols
    from ecarts
    inner join releves
        on releves.ingest_date between ecarts.jour - 28 and ecarts.jour
    left join au_loin
        on au_loin.airport_id = ecarts.airport_id
       and au_loin.jour = ecarts.jour
       and au_loin.ingest_date = releves.ingest_date

),

mesures as (

    select
        airport_id, jour,
        median(vols) filter (where ingest_date < jour and sert_de_normale)        as vols_normale,
        max(vols) filter (where ingest_date = jour)            as vols_du_jour
    from par_jour
    group by airport_id, jour

),

effectifs as (

    select airport_id, jour, count(*) as indicatifs
    from suivis
    group by airport_id, jour

),

compares as (

    select
        ecarts.airport_id, ecarts.airport_icao_code, ecarts.jour, ecarts.ecart_relatif,
        coalesce(effectifs.indicatifs, 0)                      as indicatifs,
        mesures.vols_normale,
        mesures.vols_du_jour,
        mesures.vols_du_jour / nullif(mesures.vols_normale, 0) - 1 as ecart_vols,
        fermetures.motif                                       as fermeture
    from ecarts
    left join mesures using (airport_id, jour)
    left join effectifs using (airport_id, jour)
    left join {{ ref('fermetures_connues') }} as fermetures
        on fermetures.airport_icao = ecarts.airport_icao_code
       and fermetures.mois = month(ecarts.jour)
       and fermetures.jour_du_mois = day(ecarts.jour)
       and ecarts.ecart_relatif < 0

)

select
    airport_id, airport_icao_code, jour, ecart_relatif, indicatifs,
    round(vols_normale, 2)                                     as vols_normale,
    round(vols_du_jour, 2)                                     as vols_du_jour,
    round(ecart_vols, 3)                                       as ecart_vols,
    fermeture,
    case
        when fermeture is not null then 'confirme'
        when indicatifs < 30 or coalesce(vols_normale, 0) < 3 or ecart_vols is null
            then 'inverifiable'
        when ecart_vols / ecart_relatif >= 0.5 and (ecart_relatif < 0 or ecart_vols >= 0.5)
            then 'confirme'
        when ecart_relatif between 0 and 0.5 then 'incertain'
        -- Les vols reculent alors que l'aeroport se remplit : des avions
        -- retenus au sol, peut-etre. Pas une antenne a coup sur.
        when ecart_relatif > 0 and ecart_vols < -0.15 then 'incertain'
        when ecart_vols / ecart_relatif < 0.25 then 'antenne'
        else 'incertain'
    end                                                        as verdict
from compares
