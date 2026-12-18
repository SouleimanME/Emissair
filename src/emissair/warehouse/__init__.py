"""Acces a l'entrepot DuckDB."""

from emissair.warehouse.duck import connect, describe_warehouse, query

__all__ = ["connect", "describe_warehouse", "query"]
