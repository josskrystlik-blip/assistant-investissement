"""État d'une donnée externe, toujours montré avec elle."""

from enum import StrEnum


class DataState(StrEnum):
    FRESH = "FRESH"
    STALE = "STALE"
    MISSING = "MISSING"
    UNCERTAIN = "UNCERTAIN"
