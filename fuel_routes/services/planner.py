"""Puts the pieces together: locations -> route -> stations on the route -> fuel plan."""

import time

from django.conf import settings
from django.core.cache import cache

from .geo import cumulative_miles, simplify_for_display
from .geocoding import Location, resolve_location
from .http import CallCounter
from .optimizer import Candidate, plan_fuel_stops
from .routing import get_route
from .station_index import get_station_index


def build_fuel_plan(
    start_query: str, finish_query: str, corridor_miles: float | None = None
) -> dict:
    """Full API response for one trip. Raises the service errors for the view to map."""
    started = time.perf_counter()
    conf = settings.FUEL_ROUTE
    corridor = float(corridor_miles if corridor_miles is not None else conf["CORRIDOR_MILES"])
    calls = CallCounter()

    start = resolve_location(start_query, calls)
    finish = resolve_location(finish_query, calls)

    plan_key = (
        f"plan:v1:{start.latitude:.5f},{start.longitude:.5f};"
        f"{finish.latitude:.5f},{finish.longitude:.5f};{corridor:.2f};"
        f"{conf['MAX_RANGE_MILES']};{conf['MILES_PER_GALLON']};{conf['STOP_CLUSTER_MILES']}"
    )
    cached = cache.get(plan_key)
    if cached:
        cached["start"] = start.as_dict()
        cached["finish"] = finish.as_dict()
        cached["meta"] = _meta(calls, cached=True, started=started)
        return cached

    route = get_route(start, finish, calls)
    payload = _compute(start, finish, route, corridor, conf)
    cache.set(plan_key, payload, conf["CACHE_SECONDS"])
    payload["meta"] = _meta(calls, cached=False, started=started)
    return payload


def _compute(start: Location, finish: Location, route, corridor: float, conf: dict) -> dict:
    max_range = conf["MAX_RANGE_MILES"]
    mpg = conf["MILES_PER_GALLON"]

    matches = get_station_index().along_route(route.coordinates, corridor)
    # Station mile markers come from our own polyline length; scale them to OSRM's
    # road distance so stops and totals use one consistent unit.
    geometric_length = cumulative_miles(route.coordinates)[-1] or route.distance_miles
    scale = route.distance_miles / geometric_length if geometric_length else 1.0

    by_id = {m.station.id: m for m in matches}
    candidates = [
        Candidate(station_id=m.station.id, mile=m.mile * scale, price=m.station.price)
        for m in matches
    ]
    plan = plan_fuel_stops(
        candidates,
        total_miles=route.distance_miles,
        max_range_miles=max_range,
        miles_per_gallon=mpg,
        first_stop_window_miles=conf["FIRST_STOP_WINDOW_MILES"],
        cluster_window_miles=conf["STOP_CLUSTER_MILES"],
    )

    stops = []
    for order, stop in enumerate(plan.stops, start=1):
        match = by_id[stop.candidate.station_id]
        st = match.station
        stops.append(
            {
                "order": order,
                "opis_id": st.opis_id,
                "name": st.name,
                "address": st.address,
                "city": st.city,
                "state": st.state,
                "latitude": st.latitude,
                "longitude": st.longitude,
                "price_per_gallon": round(st.price, 3),
                "mile_marker": round(stop.candidate.mile, 1),
                "distance_from_route_miles": round(match.offset_miles, 1),
                "fuel_on_arrival_gallons": round(stop.fuel_on_arrival_gallons, 2),
                "gallons_purchased": round(stop.gallons, 2),
                "cost_usd": round(stop.cost, 2),
            }
        )

    total_gallons = plan.total_gallons
    display_coords = simplify_for_display(route.coordinates)
    return {
        "start": start.as_dict(),
        "finish": finish.as_dict(),
        "summary": {
            "distance_miles": round(route.distance_miles, 1),
            "duration_hours": round(route.duration_seconds / 3600, 2),
            "total_fuel_cost_usd": round(plan.total_cost, 2),
            "total_gallons": round(total_gallons, 2),
            "average_price_per_gallon": (
                round(plan.total_cost / total_gallons, 3) if total_gallons else None
            ),
            "number_of_stops": len(stops),
            "stations_considered": len(candidates),
        },
        "assumptions": {
            "max_range_miles": max_range,
            "miles_per_gallon": mpg,
            "tank_capacity_gallons": round(max_range / mpg, 2),
            "corridor_miles": corridor,
            "stop_cluster_miles": conf["STOP_CLUSTER_MILES"],
            "starting_fuel": (
                "Empty tank: the truck has just enough reserve to reach the first station "
                "(within the first "
                f"{conf['FIRST_STOP_WINDOW_MILES']:.0f} miles), and that fuel is bought back there."
            ),
        },
        "fuel_stops": stops,
        "route": {
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": display_coords},
            "properties": {"provider": "OSRM", "points": len(display_coords)},
        },
    }


def _meta(calls: CallCounter, cached: bool, started: float) -> dict:
    return {
        "cached": cached,
        "external_api_calls": calls.total,
        "external_api_calls_by_service": calls.as_dict(),
        "compute_time_ms": round((time.perf_counter() - started) * 1000, 1),
    }
