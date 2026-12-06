import numpy as np
import pytest

from fuel_routes.services.geo import (
    cumulative_miles,
    haversine_miles,
    normalize_place_name,
    resample_polyline,
)
from fuel_routes.services.station_index import StationIndex, StationRecord


def test_haversine_chicago_to_new_york():
    assert haversine_miles(41.8781, -87.6298, 40.7128, -74.0060) == pytest.approx(711, abs=3)


def test_normalize_place_name():
    assert normalize_place_name("St. Louis") == normalize_place_name("Saint Louis") == "stlouis"
    assert normalize_place_name("Mc Calla") == normalize_place_name("McCalla")


def test_resample_keeps_total_length():
    line = np.array([[-90.0, 40.0], [-89.0, 40.0], [-89.0, 41.0]])
    samples, marks = resample_polyline(line, 1.0)
    assert marks[-1] == pytest.approx(cumulative_miles(line)[-1])
    assert np.allclose(samples[-1], line[-1])


def station(i, lat, lon, price=3.0):
    return StationRecord(
        id=i,
        opis_id=i,
        name=f"S{i}",
        address="",
        city="",
        state="IL",
        price=price,
        latitude=lat,
        longitude=lon,
    )


def test_index_finds_stations_near_route_with_mile_markers():
    # Straight east-west route along latitude 40, about 106 miles long.
    route = np.array([[-90.0, 40.0], [-88.0, 40.0]])
    index = StationIndex(
        [
            station(1, 40.02, -89.95),  # ~1.4 mi off route, near the start
            station(2, 40.05, -88.5),  # ~3.5 mi off route, 3/4 of the way
            station(3, 41.0, -89.0),  # 69 mi off route
        ]
    )
    matches = index.along_route(route, corridor_miles=10)
    assert [m.station.id for m in matches] == [1, 2]
    assert matches[0].mile == pytest.approx(2.6, abs=1)
    assert matches[1].mile == pytest.approx(79.5, abs=1)
    assert matches[1].offset_miles == pytest.approx(3.45, abs=0.3)
