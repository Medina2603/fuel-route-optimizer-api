"""In-memory spatial index of fuel stations.

The ~6,600 stations are read from the database once per process and kept in
numpy arrays. Matching them to a route then costs a few milliseconds and no
database or network call.
"""

import threading
from dataclasses import dataclass

import numpy as np
from scipy.spatial import cKDTree

from .geo import chord_to_miles, miles_to_chord, resample_polyline, to_unit_vectors

ROUTE_SAMPLE_STEP_MILES = 0.5


@dataclass(frozen=True)
class StationRecord:
    id: int
    opis_id: int
    name: str
    address: str
    city: str
    state: str
    price: float
    latitude: float
    longitude: float


@dataclass(frozen=True)
class RouteMatch:
    station: StationRecord
    mile: float  # position along the route
    offset_miles: float  # distance between the station and the route


class StationIndex:
    def __init__(self, stations: list[StationRecord]):
        self.stations = stations
        self.lats = np.array([s.latitude for s in stations], dtype=float)
        self.lons = np.array([s.longitude for s in stations], dtype=float)
        self.xyz = to_unit_vectors(self.lats, self.lons) if stations else np.empty((0, 3))

    def __len__(self) -> int:
        return len(self.stations)

    def along_route(self, route_coords: np.ndarray, corridor_miles: float) -> list[RouteMatch]:
        """Stations within `corridor_miles` of a [lon, lat] route, with their mile marker."""
        if not self.stations or len(route_coords) < 2:
            return []

        # Cheap pre-filter: bounding box of the route plus the corridor (1 degree ~ 69 miles,
        # widened for longitude at northern latitudes).
        pad_lat = corridor_miles / 69.0 + 0.05
        pad_lon = pad_lat / max(np.cos(np.radians(np.abs(route_coords[:, 1]).max())), 0.2)
        mask = (
            (self.lats >= route_coords[:, 1].min() - pad_lat)
            & (self.lats <= route_coords[:, 1].max() + pad_lat)
            & (self.lons >= route_coords[:, 0].min() - pad_lon)
            & (self.lons <= route_coords[:, 0].max() + pad_lon)
        )
        candidates = np.flatnonzero(mask)
        if candidates.size == 0:
            return []

        # Points every half mile along the route; each station takes the mile of its nearest point.
        samples, marks = resample_polyline(route_coords, ROUTE_SAMPLE_STEP_MILES)
        tree = cKDTree(to_unit_vectors(samples[:, 1], samples[:, 0]))
        limit = miles_to_chord(corridor_miles + ROUTE_SAMPLE_STEP_MILES / 2)
        dist, idx = tree.query(self.xyz[candidates], distance_upper_bound=limit)

        found = np.isfinite(dist)
        offsets = chord_to_miles(dist[found])
        matches = [
            RouteMatch(
                station=self.stations[station_pos],
                mile=float(marks[sample_pos]),
                offset_miles=float(offset),
            )
            for station_pos, sample_pos, offset in zip(
                candidates[found], idx[found], offsets, strict=True
            )
            if offset <= corridor_miles
        ]
        matches.sort(key=lambda m: m.mile)
        return matches


_index: StationIndex | None = None
_lock = threading.Lock()


def get_station_index() -> StationIndex:
    """Build the index on first use, then reuse it for every request in this process."""
    global _index
    if _index is None:
        with _lock:
            if _index is None:
                _index = _load_from_db()
    return _index


def reset_station_index() -> None:
    global _index
    with _lock:
        _index = None


def _load_from_db() -> StationIndex:
    from fuel_routes.models import FuelStation

    rows = FuelStation.objects.values_list(
        "id", "opis_id", "name", "address", "city", "state", "price", "latitude", "longitude"
    )
    return StationIndex(
        [
            StationRecord(
                id=r[0],
                opis_id=r[1],
                name=r[2],
                address=r[3],
                city=r[4],
                state=r[5],
                price=float(r[6]),
                latitude=r[7],
                longitude=r[8],
            )
            for r in rows
        ]
    )
