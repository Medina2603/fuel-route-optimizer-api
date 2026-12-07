# Fuel Route Optimizer API

A Django REST API that takes a start and a finish location in the USA and returns:

- the driving route (GeoJSON, plus a ready-to-open Leaflet map page),
- the most cost-effective places to fuel up along it, for a truck with a **500-mile range**,
- the total money spent on fuel, at **10 miles per gallon**.

**Demo video:** https://www.loom.com/share/beb1bb59874a411bba0037f52e3c3279

Fuel prices come from the provided list (`data/fuel-prices.csv`). Routing uses the free
[OSRM](https://project-osrm.org/) API: **one external call per new trip, zero for a repeated one**.

```
GET /api/v1/route/?start=Chicago, IL&finish=Denver, CO
```

| | Cold request | Repeated request |
|---|---|---|
| External API calls | 1 (OSRM) | 0 |
| Time | ~0.7–1.5 s (almost all of it is the OSRM call) | ~2 ms |
| Our own computation | ~15 ms for a 3,300-mile route | — |

## Quick start

With [uv](https://docs.astral.sh/uv/) (Python 3.14, Django 6.1):

```bash
uv sync
uv run python manage.py migrate
uv run python manage.py load_stations      # loads 6,621 geocoded stations
uv run python manage.py runserver
```

Or with Docker (API + Redis cache):

```bash
docker compose up --build                  # http://localhost:8000
```

Then open <http://localhost:8000/api/v1/route/map/?start=Los%20Angeles,%20CA&finish=New%20York,%20NY>
or import `postman/fuel-route-optimizer.postman_collection.json` into Postman.

Tests: `uv run pytest` (33 tests, no network needed; OSRM and Nominatim are mocked).

## API

### `GET /api/v1/route/` or `POST /api/v1/route/`

| Parameter | Required | Description |
|---|---|---|
| `start` | yes | `"City, ST"`, `"City, State"`, `"lat,lon"` or a US street address |
| `finish` | yes | same formats |
| `corridor_miles` | no | how far from the route a station may be (1–25, default 10) |

```bash
curl "http://localhost:8000/api/v1/route/?start=Chicago,%20IL&finish=Denver,%20CO"

curl -X POST http://localhost:8000/api/v1/route/ \
     -H "Content-Type: application/json" \
     -d '{"start": "Chicago, IL", "finish": "Denver, CO"}'
```

Response (shortened):

```json
{
  "summary": {
    "distance_miles": 1002.7,
    "duration_hours": 17.8,
    "total_fuel_cost_usd": 291.61,
    "total_gallons": 100.27,
    "average_price_per_gallon": 2.908,
    "number_of_stops": 5,
    "stations_considered": 202
  },
  "meta": {"cached": false, "external_api_calls": 1, "external_api_calls_by_service": {"osrm": 1}, "compute_time_ms": 991.3},
  "map_url": "http://localhost:8000/api/v1/route/map/?start=Chicago%2C+IL&finish=Denver%2C+CO",
  "start":  {"query": "Chicago, IL", "latitude": 41.83705, "longitude": -87.68494, "source": "local_places"},
  "finish": {"query": "Denver, CO",  "latitude": 39.76185, "longitude": -104.88111, "source": "local_places"},
  "assumptions": {"max_range_miles": 500.0, "miles_per_gallon": 10.0, "tank_capacity_gallons": 50.0, "...": "..."},
  "fuel_stops": [
    {
      "order": 2,
      "name": "KUM & GO #0267",
      "address": "I-80, EXIT 267 & SR 38",
      "city": "Tipton", "state": "IA",
      "latitude": 41.770121, "longitude": -91.128281,
      "price_per_gallon": 2.982,
      "mile_marker": 202.4,
      "distance_from_route_miles": 8.6,
      "fuel_on_arrival_gallons": 0.0,
      "gallons_purchased": 11.97,
      "cost_usd": 35.71
    }
  ],
  "route": {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[-87.68489, 41.83706], "..."]}}
}
```

`route` is a GeoJSON Feature, so it drops straight into Leaflet, Mapbox or geojson.io.
`map_url` opens a page that draws the route and numbered fuel stops; it reuses the cached plan,
so it makes no extra external call.

Errors: `400` invalid input or a place outside the USA, `422` no drivable route or a gap
longer than 500 miles without stations, `502` the free routing/geocoding service failed.

Other endpoints: `GET /api/v1/route/map/` (HTML map), `GET /api/v1/health/`.

## How it works

Every design choice, with the reasons and the rejected alternatives, is in
[`docs/DECISIONS.md`](docs/DECISIONS.md).

```
start, finish ──► resolve locations ──► OSRM route (1 call, cached)
                   (local, 0 calls)            │
                                                ▼
                     in-memory KD-tree ──► stations within 10 mi of the route,
                     of 6,621 stations       each with its mile marker
                                                │
                                                ▼
                                    greedy fuel plan (500 mi, 10 mpg)
                                                │
                                                ▼
                                  JSON + GeoJSON, cached by trip
```

**1. Locations, without spending API calls.** `"Chicago, IL"` and `"Austin, Texas"` are looked up
in a local copy of the US Census place list (32,000 places), and `"lat,lon"` needs no lookup.
Only free-text addresses go to OpenStreetMap Nominatim (1 call each, cached). So a typical
request makes exactly one external call, OSRM; the worst case is three.

**2. Route.** One OSRM call returns distance, duration and the full geometry.

**3. Stations along the route.** Station coordinates are loaded once per process into numpy
arrays. For each request the route is sampled every half mile and put in a KD-tree (3D unit-sphere
coordinates, so distances are real distances). Stations inside the route's bounding box query
their nearest sample: that gives their distance to the route and their mile marker. This takes a
few milliseconds.

**4. Fuel plan** (`fuel_routes/services/optimizer.py`). This is the classic "gas station
problem", and a greedy rule solves it optimally for a fixed route:

- at each stop, if a **cheaper** station (or the destination) is within one tank, buy **just
  enough** fuel to reach the first such station;
- otherwise this is the cheapest fuel in reach: **fill the tank** and go to the cheapest station
  within range.

Pure greedy also makes silly stops, like buying 0.2 gallons to reach a station two miles ahead
that is one cent cheaper. So, before planning, a station is ignored if a cheaper one is within
25 miles along the route (`STOP_CLUSTER_MILES`). On Los Angeles → New York this removes 4 of 17
stops and costs $0.31 more. If the filter would make the trip impossible, the planner falls back
to all stations.

**5. Caching.** Django's cache (Redis in Docker, in-memory otherwise) stores the OSRM route by
coordinates, the Nominatim results by text, and the final plan by trip, for 24 hours.

## Data preparation (done once, already committed)

The price list has no coordinates, and geocoding at request time would be slow and would break
the call budget. So `python manage.py geocode_stations` resolves them once, offline, and writes
`data/fuel_stations_geocoded.csv`:

- Canadian rows are dropped (the task is USA only): 620 rows.
- Duplicate OPIS IDs (same stop listed with several prices) keep the **lowest** price:
  8,151 rows become 6,626 US stations.
- City + State is matched against the US Census Gazetteer (places and county subdivisions,
  free): 6,453 stations. The remaining towns go to Nominatim at 1 request/second: 168 more.
  5 stations could not be resolved and are left out.

Station addresses are highway exits (`"I-44, EXIT 283 & US-69"`) that street geocoders cannot
place, so each station uses its **town's** coordinates. That is usually within a few miles of the
exit, which is why the default corridor is 10 miles.

`python manage.py load_stations` loads that CSV into the database (SQLite by default).

## Assumptions and limits

- **Starting fuel.** The tank starts empty, so the total cost covers every mile of the trip. The
  truck is assumed to have just enough reserve to reach the cheapest station within the first
  30 miles (or the first station on the route if there is none that close), and that fuel is
  bought back there.
- **Detours** to stations up to 10 miles off the route are not added to the distance or the cost.
  Each stop shows `distance_from_route_miles`.
- **California** has only 16 stations in the price list, so trips starting there make their first
  stop in Nevada or Arizona.
- The public OSRM server is a free demo service with no SLA. For production, point
  `OSRM_BASE_URL` at a self-hosted OSRM (or swap the client for OpenRouteService).

## Configuration

Environment variables (defaults in `config/settings.py`): `MAX_RANGE_MILES` (500),
`MILES_PER_GALLON` (10), `CORRIDOR_MILES` (10), `FIRST_STOP_WINDOW_MILES` (30),
`STOP_CLUSTER_MILES` (25), `OSRM_BASE_URL`, `NOMINATIM_BASE_URL`, `REDIS_URL`,
`ROUTE_CACHE_SECONDS`, `DJANGO_DEBUG`, `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`.

## Project layout

```
config/                      Django settings and root URLs
fuel_routes/
  models.py                  FuelStation
  views.py, serializers.py   REST endpoints and the map page
  services/
    geocoding.py             "City, ST" / "lat,lon" / address -> coordinates
    routing.py               OSRM client (one call, cached)
    station_index.py         in-memory KD-tree: stations near a route
    optimizer.py             cheapest fuel plan (pure Python, unit tested)
    planner.py               ties it together, builds the response
  management/commands/
    geocode_stations.py      one-off: price list -> geocoded CSV
    load_stations.py         geocoded CSV -> database
  templates/fuel_routes/map.html   Leaflet map
  tests/                     pytest suite
data/                        price list, geocoded stations, US places
postman/                     Postman collection
```
