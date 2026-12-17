{{
    config(
        materialized = "table"
    )
}}

/*
    CO2 estime de chaque vol, pour repondre a "quel vol, quel avion a le plus
    emis ?". Le calcul est celui de `int_vols_co2` (methode EMEP/EEA) : cette
    table l'expose a la couche gold, avec ce qu'il faut pour nommer le vol.

    Grain : un vol complet de passagers, estime. Memes exclusions que l'indice
    carbone : fret, aviation d'affaires, types inconnus, vols de moins de
    150 km. Le controle `assert_co2_des_vols_egal_a_l_indice` verifie que la
    somme des vols retombe sur le total de `fct_efficacite_compagnies`.

    Ce qui y manque, comme dans l'indice : le remplissage reel, la
    configuration propre a chaque compagnie, le fret en soute.
*/

select
    co2.flight_id,
    flights.aircraft_icao24,
    aircraft.registration,
    flights.callsign,
    co2.airline_icao,
    co2.airline_name,
    flights.departure_iata,
    flights.departure_icao,
    flights.arrival_iata,
    flights.arrival_icao,
    co2.first_seen,
    co2.last_seen,
    co2.distance_km,
    co2.aircraft_type,
    co2.aircraft_category,
    co2.is_new_generation,
    co2.seats,
    co2.fuel_kg,
    co2.co2_kg,
    co2.co2_kg / co2.seats                      as co2_kg_par_siege,
    1000 * co2.co2_kg / co2.seat_km             as g_co2_siege_km
from {{ ref('int_vols_co2') }} as co2
inner join {{ ref('fct_flights') }} as flights
    on co2.flight_id = flights.flight_id
left join {{ ref('dim_aircraft') }} as aircraft
    on flights.aircraft_icao24 = aircraft.aircraft_icao24
