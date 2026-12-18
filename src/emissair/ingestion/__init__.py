"""Couche d'ingestion : ecrit la donnee brute dans le lac (couche bronze)."""

from emissair.ingestion.air_quality import IngestedAirQuality, ingest_air_quality
from emissair.ingestion.carburant import ingest_carburant
from emissair.ingestion.fleet import ingest_aircraft_db, ingest_airlines
from emissair.ingestion.reference import IngestedReference, ingest_airports
from emissair.ingestion.states import IngestedSnapshot, ingest_states

__all__ = [
    "IngestedAirQuality",
    "IngestedReference",
    "IngestedSnapshot",
    "ingest_air_quality",
    "ingest_aircraft_db",
    "ingest_airlines",
    "ingest_airports",
    "ingest_carburant",
    "ingest_states",
]
