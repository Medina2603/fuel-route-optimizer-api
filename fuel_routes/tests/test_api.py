import re

import numpy as np
import pytest
import requests
import responses

from fuel_routes.models import FuelStation
from fuel_routes.services.station_index import reset_station_index

OSRM_URL = re.compile(r"https://router\.project-osrm\.org/route/v1/driving/.*")

# A straight route east to west along latitude 40, about 690 miles (-88 to -101 lon).
ROUTE_COORDS = np.column_stack((np.linspace(-88.0, -101.0, 200), np.full(200, 40.0))).tolist()


def osrm_ok(distance_miles=690.0):
    return {
        "code": "Ok",
        "routes": [
            {
                "distance": distance_miles * 1609.344,
                "duration": distance_miles / 60 * 3600,
                "geometry": {"type": "LineString", "coordinates": ROUTE_COORDS},
            }
        ],
    }


@pytest.fixture
def stations(db):
    rows = [
        (1, "START STOP", 40.01, -88.05, "3.400"),
        (2, "CHEAP MIDWAY", 40.02, -93.0, "2.800"),
        (3, "PRICEY LATE", 40.03, -97.0, "3.900"),
        (4, "FAR AWAY", 45.0, -95.0, "1.000"),  # cheap but nowhere near the route
    ]
    for opis_id, name, lat, lon, price in rows:
        FuelStation.objects.create(
            opis_id=opis_id,
            name=name,
            address="I-80",
            city="Town",
            state="NE",
            price=price,
            latitude=lat,
            longitude=lon,
            geocode_source="census_place",
        )
    reset_station_index()
    yield
    reset_station_index()


@responses.activate
def test_route_plan_happy_path(client, stations):
    responses.get(OSRM_URL, json=osrm_ok())
    resp = client.get("/api/v1/route/", {"start": "40.0,-88.0", "finish": "40.0,-101.0"})
    assert resp.status_code == 200
    body = resp.json()

    names = [s["name"] for s in body["fuel_stops"]]
    assert names[0] == "START STOP"
    assert "CHEAP MIDWAY" in names
    assert "FAR AWAY" not in names
    assert body["summary"]["total_gallons"] == pytest.approx(69, abs=0.1)
    assert body["summary"]["total_fuel_cost_usd"] == pytest.approx(
        sum(s["cost_usd"] for s in body["fuel_stops"]), abs=0.05
    )
    assert body["route"]["geometry"]["type"] == "LineString"
    assert body["meta"]["external_api_calls"] == 1
    assert "/api/v1/route/map/" in body["map_url"]


@responses.activate
def test_second_request_is_cached_and_makes_no_external_call(client, stations):
    responses.get(OSRM_URL, json=osrm_ok())
    params = {"start": "40.0,-88.0", "finish": "40.0,-101.0"}
    client.get("/api/v1/route/", params)
    second = client.get("/api/v1/route/", params).json()
    assert second["meta"]["cached"] is True
    assert second["meta"]["external_api_calls"] == 0
    assert len(responses.calls) == 1


@responses.activate
def test_post_json_body(client, stations):
    responses.get(OSRM_URL, json=osrm_ok())
    resp = client.post(
        "/api/v1/route/",
        {"start": "40.0,-88.0", "finish": "40.0,-101.0"},
        content_type="application/json",
    )
    assert resp.status_code == 200


def test_missing_finish_is_400(client, db):
    resp = client.get("/api/v1/route/", {"start": "Chicago, IL"})
    assert resp.status_code == 400
    assert "finish" in resp.json()["details"]


def test_location_outside_usa_is_400(client, db):
    resp = client.get("/api/v1/route/", {"start": "48.85,2.35", "finish": "Chicago, IL"})
    assert resp.status_code == 400


@responses.activate
def test_no_route_is_422(client, stations):
    responses.get(OSRM_URL, json={"code": "NoRoute", "message": "Impossible route"})
    resp = client.get("/api/v1/route/", {"start": "21.3,-157.8", "finish": "40.0,-101.0"})
    assert resp.status_code == 422


@responses.activate
def test_routing_service_down_is_502(client, stations):
    responses.get(OSRM_URL, body=requests.ConnectionError("boom"))
    resp = client.get("/api/v1/route/", {"start": "40.0,-88.0", "finish": "40.0,-101.0"})
    assert resp.status_code == 502


@responses.activate
def test_map_page_renders(client, stations):
    responses.get(OSRM_URL, json=osrm_ok())
    resp = client.get("/api/v1/route/map/", {"start": "40.0,-88.0", "finish": "40.0,-101.0"})
    assert resp.status_code == 200
    assert b"leaflet" in resp.content
    assert b"CHEAP MIDWAY" in resp.content


def test_health(client, stations):
    assert client.get("/api/v1/health/").json() == {"status": "ok", "stations_loaded": 4}


@responses.activate
def test_post_without_trailing_slash(client, stations):
    responses.get(OSRM_URL, json=osrm_ok())
    resp = client.post(
        "/api/v1/route",
        {"start": "40.0,-88.0", "finish": "40.0,-101.0"},
        content_type="application/json",
    )
    assert resp.status_code == 200
