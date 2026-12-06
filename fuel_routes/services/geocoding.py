"""Turn the user's start/finish text into coordinates, with as few external calls as possible.

Accepted inputs, tried in this order:

1. "lat,lon" ("41.8781,-87.6298"): no lookup at all.
2. "City, ST" or "City, State" ("Chicago, IL", "Austin, Texas"): looked up in the
   local US Census place list (data/us_places.csv), no external call.
3. Anything else (a street address, a landmark): one call to OpenStreetMap
   Nominatim, cached, limited to the USA.
"""

import csv
import re
import threading
from dataclasses import asdict, dataclass

import requests
from django.conf import settings
from django.core.cache import cache

from .geo import STATE_BY_NAME, US_STATES, is_in_usa_bbox, normalize_place_name
from .http import CallCounter, ExternalServiceError

LAT_LON_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


class LocationError(Exception):
    """The input cannot be turned into a location inside the USA."""


@dataclass(frozen=True)
class Location:
    query: str
    latitude: float
    longitude: float
    label: str
    source: str  # "coordinates", "local_places" or "nominatim"

    def as_dict(self) -> dict:
        return asdict(self)


_places: dict[tuple[str, str], tuple[str, float, float]] | None = None
_places_lock = threading.Lock()


def _load_places() -> dict[tuple[str, str], tuple[str, float, float]]:
    global _places
    if _places is None:
        with _places_lock:
            if _places is None:
                places = {}
                with open(settings.FUEL_ROUTE["PLACES_CSV"], newline="") as fh:
                    for row in csv.DictReader(fh):
                        places[(row["key"], row["state"])] = (
                            row["name"],
                            float(row["latitude"]),
                            float(row["longitude"]),
                        )
                _places = places
    return _places


def _parse_state(text: str) -> str | None:
    text = text.strip().rstrip(".")
    text = re.sub(r"\s+\d{5}(-\d{4})?$", "", text)  # "TX 78701" -> "TX"
    text = re.sub(r",?\s*(usa|us|united states)$", "", text, flags=re.I).strip()
    if text.upper() in US_STATES:
        return text.upper()
    return STATE_BY_NAME.get(text.lower())


def lookup_local_place(query: str) -> Location | None:
    """'Chicago, IL' / 'Austin, Texas' / 'Boise, ID, USA' -> Location, without network."""
    parts = [p.strip() for p in query.split(",") if p.strip()]
    if parts and parts[-1].lower() in {"usa", "us", "united states"}:
        parts = parts[:-1]
    if len(parts) != 2:
        return None
    state = _parse_state(parts[1])
    if not state:
        return None
    hit = _load_places().get((normalize_place_name(parts[0]), state))
    if not hit:
        return None
    name, lat, lon = hit
    return Location(
        query=query, latitude=lat, longitude=lon, label=f"{name}, {state}", source="local_places"
    )


def resolve_location(query: str, calls: CallCounter) -> Location:
    query = (query or "").strip()
    if not query:
        raise LocationError("Location is empty.")

    match = LAT_LON_RE.match(query)
    if match:
        lat, lon = float(match.group(1)), float(match.group(2))
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise LocationError(f"'{query}' is not a valid 'latitude,longitude' pair.")
        if not is_in_usa_bbox(lat, lon):
            raise LocationError(f"'{query}' is outside the USA.")
        return Location(
            query=query,
            latitude=lat,
            longitude=lon,
            label=f"{lat:.5f}, {lon:.5f}",
            source="coordinates",
        )

    local = lookup_local_place(query)
    if local:
        return local

    return _nominatim(query, calls)


def _nominatim(query: str, calls: CallCounter) -> Location:
    cache_key = f"geocode:v1:{normalize_place_name(query)}"
    cached = cache.get(cache_key)
    if cached:
        return Location(**{**cached, "query": query})

    conf = settings.FUEL_ROUTE
    calls.increment("nominatim")
    try:
        resp = requests.get(
            f"{conf['NOMINATIM_BASE_URL']}/search",
            params={"q": query, "countrycodes": "us", "format": "jsonv2", "limit": 1},
            headers={"User-Agent": conf["HTTP_USER_AGENT"]},
            timeout=conf["HTTP_TIMEOUT_SECONDS"],
        )
        resp.raise_for_status()
        results = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise ExternalServiceError(f"Geocoding service unavailable: {exc}") from exc

    if not results:
        raise LocationError(f"Could not find '{query}' in the USA.")
    top = results[0]
    location = Location(
        query=query,
        latitude=float(top["lat"]),
        longitude=float(top["lon"]),
        label=top.get("display_name", query),
        source="nominatim",
    )
    cache.set(cache_key, location.as_dict(), conf["CACHE_SECONDS"])
    return location
