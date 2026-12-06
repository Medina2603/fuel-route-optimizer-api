import pytest
import responses

from fuel_routes.services.geocoding import LocationError, resolve_location
from fuel_routes.services.http import CallCounter


def test_coordinates_need_no_lookup():
    calls = CallCounter()
    loc = resolve_location("41.8781, -87.6298", calls)
    assert (loc.latitude, loc.longitude, loc.source) == (41.8781, -87.6298, "coordinates")
    assert calls.total == 0


def test_coordinates_outside_usa_are_rejected():
    with pytest.raises(LocationError):
        resolve_location("48.8566,2.3522", CallCounter())


@pytest.mark.parametrize("query", ["Chicago, IL", "chicago, illinois", "Chicago, IL, USA"])
def test_city_state_resolved_locally(query):
    calls = CallCounter()
    loc = resolve_location(query, calls)
    assert loc.source == "local_places"
    assert loc.latitude == pytest.approx(41.84, abs=0.2)
    assert calls.total == 0


@responses.activate
def test_free_text_falls_back_to_nominatim_and_is_cached():
    responses.get(
        "https://nominatim.openstreetmap.org/search",
        json=[{"lat": "38.8977", "lon": "-77.0365", "display_name": "White House"}],
    )
    calls = CallCounter()
    first = resolve_location("1600 Pennsylvania Ave NW, Washington DC", calls)
    second = resolve_location("1600 Pennsylvania Ave NW, Washington DC", calls)
    assert first.label == second.label == "White House"
    assert calls.total == 1
    assert len(responses.calls) == 1


@responses.activate
def test_unknown_place_is_a_location_error():
    responses.get("https://nominatim.openstreetmap.org/search", json=[])
    with pytest.raises(LocationError):
        resolve_location("Nowhere Special 12345", CallCounter())
