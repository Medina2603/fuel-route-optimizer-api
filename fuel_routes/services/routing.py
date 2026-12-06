"""Driving route from the free OSRM API: one HTTP call returns distance, duration and geometry."""

from dataclasses import dataclass

import numpy as np
import requests
from django.conf import settings
from django.core.cache import cache

from .geocoding import Location
from .http import CallCounter, ExternalServiceError

METERS_PER_MILE = 1609.344


class RouteNotFoundError(Exception):
    """OSRM has no drivable route between the two points."""


@dataclass
class Route:
    distance_miles: float
    duration_seconds: float
    coordinates: np.ndarray  # shape (n, 2), [lon, lat]


def _cache_key(start: Location, finish: Location) -> str:
    return (
        f"route:v1:{start.latitude:.5f},{start.longitude:.5f};"
        f"{finish.latitude:.5f},{finish.longitude:.5f}"
    )


def get_route(start: Location, finish: Location, calls: CallCounter) -> Route:
    key = _cache_key(start, finish)
    cached = cache.get(key)
    if cached:
        return Route(
            distance_miles=cached["distance_miles"],
            duration_seconds=cached["duration_seconds"],
            coordinates=np.frombuffer(cached["coordinates"], dtype=np.float64).reshape(-1, 2),
        )

    conf = settings.FUEL_ROUTE
    url = (
        f"{conf['OSRM_BASE_URL']}/route/v1/driving/"
        f"{start.longitude},{start.latitude};{finish.longitude},{finish.latitude}"
    )
    calls.increment("osrm")
    try:
        resp = requests.get(
            url,
            params={"overview": "full", "geometries": "geojson", "steps": "false"},
            headers={"User-Agent": conf["HTTP_USER_AGENT"]},
            timeout=conf["HTTP_TIMEOUT_SECONDS"],
        )
        data = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise ExternalServiceError(f"Routing service unavailable: {exc}") from exc

    if data.get("code") != "Ok" or not data.get("routes"):
        if data.get("code") in {"NoRoute", "NoSegment"}:
            raise RouteNotFoundError(
                f"No drivable route between '{start.label}' and '{finish.label}'."
            )
        raise ExternalServiceError(
            f"Routing service error: {data.get('code')} {data.get('message', '')}".strip()
        )

    best = data["routes"][0]
    coords = np.asarray(best["geometry"]["coordinates"], dtype=np.float64)
    route = Route(
        distance_miles=best["distance"] / METERS_PER_MILE,
        duration_seconds=best["duration"],
        coordinates=coords,
    )
    cache.set(
        key,
        {
            "distance_miles": route.distance_miles,
            "duration_seconds": route.duration_seconds,
            "coordinates": coords.tobytes(),
        },
        conf["CACHE_SECONDS"],
    )
    return route
