# Design decisions

Every non-obvious choice in this project, why it was made, and what was rejected.
Numbers quoted here were measured on this code and data.

## 1. Scope and delivery

**1.1 Local run + Docker, no hosted deployment.**
The assignment asks for the GitHub code and a Loom demo with Postman; it does not ask for a public
URL. A free host would add cold starts and the risk that the public OSRM demo server throttles
datacenter traffic, which could make the reviewer's first impression a timeout. Instead the repo
runs with one command (`docker compose up --build`) or three (`uv sync`, `migrate`,
`load_stations`, `runserver`).

**1.2 Django 6.1 + Django REST Framework, Python 3.14.**
"Latest stable Django" was a requirement (6.1.4 at the time of writing). DRF adds input
validation (serializers), content negotiation and the browsable API with very little code, and is
the stack named in the job post.

**1.3 Both `GET` and `POST` on `/api/v1/route/`.**
`GET` makes the result linkable and easy to try in a browser; `POST` with a JSON body is what most
API clients expect. Both go through the same serializer and planner. The `/v1/` prefix leaves room
for breaking changes.

## 2. External APIs (the "one call is ideal" rule)

**2.1 Routing: OSRM public server.**
Free, no API key, and one request returns distance, duration and the full geometry
(`overview=full&geometries=geojson`). Rejected:
- *OpenRouteService*: also free, but needs an API key the reviewer would have to create.
- *Google / Mapbox*: need billing accounts or keys.
The client is isolated in `services/routing.py`, and `OSRM_BASE_URL` can point to a self-hosted
OSRM for production, since the public demo has no SLA.

**2.2 Start/finish geocoding with zero external calls when possible.**
Geocoding the two inputs with an API would turn one call into three. So inputs are resolved in
this order:
1. `"lat,lon"`: parsed directly.
2. `"City, ST"` / `"City, State"`: looked up in `data/us_places.csv`, a local copy of the US Census
   Gazetteer (32,793 names), loaded into memory once.
3. Anything else (street address, landmark): one Nominatim call, cached by text.

Typical request: 1 external call (OSRM). Worst case: 3 (two addresses + route), which the
assignment calls acceptable. Every response reports the exact count in `meta.external_api_calls`,
so the claim is checkable in the demo.

**2.3 Locations outside the USA are rejected early.**
Coordinates are checked against a USA bounding box (Alaska and Hawaii included) and Nominatim is
called with `countrycodes=us`. Unreachable places (Honolulu to Boston) are reported by OSRM and
returned as 422.

## 3. Fuel price data

**3.1 Stations are geocoded once, offline, and the result is committed.**
The CSV has no coordinates. Geocoding 6,600 stations per request is impossible, and doing it at
startup would depend on a network service. `manage.py geocode_stations` does it once and writes
`data/fuel_stations_geocoded.csv`, so the reviewer never needs to run it.

**3.2 Town coordinates, not the exact address.**
Addresses are highway exits ("I-44, EXIT 283 & US-69"), which street geocoders do not resolve. The
City + State pair is matched against the US Census Gazetteer (free, official, offline):
- places (cities, towns, CDPs): 6,329 stations,
- county subdivisions (townships): 124 more,
- Nominatim for the 131 towns left, one request per unique town at 1 req/s
  (its usage policy): 168 more,
- 5 stations could not be resolved and are dropped.

Name matching normalizes legal suffixes and spellings ("Boise City city" -> "Boise",
"Mc Calla" == "McCalla", "St." == "Saint"). Trade-off: a station sits at its town's centroid,
usually a few miles from the real exit. Decision 4.2 compensates for that.

**3.3 Canadian rows are dropped.** 620 rows are in Canadian provinces; the task is USA only.

**3.4 Duplicate station IDs keep the lowest price.**
678 OPIS IDs appear more than once (same stop, different name spellings or rack IDs, different
prices). One station per ID avoids showing the same stop twice; the lowest price is what a driver
can actually get there. Result: 8,151 rows -> 6,626 US stations.

**3.5 Database: SQLite, loaded by `load_stations`.**
The station list is read-only reference data loaded into memory, so the database is not on the hot
path. SQLite keeps setup at zero. The model is plain Django ORM, so switching to PostgreSQL is a
settings change. PostGIS was considered and rejected: a spatial database is overkill for 6,600
points that fit in memory (decision 4.1).

## 4. Matching stations to the route

**4.1 In-memory index, loaded once per process.**
Station coordinates go into numpy arrays on first use (32 ms) and stay there. Per request there
are no database queries.

**4.2 Corridor of 10 miles (`CORRIDOR_MILES`, overridable per request from 1 to 25).**
Wide enough to absorb the town-centroid imprecision (3.2), narrow enough that stations are
realistic stops. Each stop reports `distance_from_route_miles` so the user sees the detour.

**4.3 Algorithm: resample + KD-tree on 3D unit vectors.**
1. Pre-filter stations to the route's bounding box plus the corridor (cheap numpy mask).
2. Resample the route every 0.5 mile, because OSRM vertices can be kilometres apart on straight
   interstates.
3. Convert lat/lon to 3D points on a unit sphere, so straight-line distance in the KD-tree maps to
   real surface distance (no distortion near the poles, unlike raw lat/lon).
4. Each candidate station queries its nearest route sample, which gives its distance to the route
   and its mile marker.

Cost: about 15 ms for a 3,300-mile route. A station's mile marker is accurate to about 0.25 mile.
Rejected: Shapely `line_locate_point` (needs a projected coordinate system across the whole USA),
PostGIS (decision 3.5), brute force (millions of distance computations).

**4.4 Mile markers scaled to OSRM's distance.**
The length of the polyline computed with haversine differs slightly from OSRM's road distance.
Markers are scaled so that stops, the total distance and the fuel totals use the same units, and
total gallons equal distance / 10 exactly.

## 5. The fuel plan

**5.1 Greedy algorithm (the "gas station problem").**
For each stop along the route:
- if a cheaper station, or the destination, is within one tank (500 miles), buy just enough fuel
  to reach the first one;
- otherwise this is the cheapest fuel within reach: fill the tank and go to the cheapest station
  in range (on a tie, the farthest one).

Why it is optimal: any fuel bought here and burned after a cheaper station was reachable could have
been bought at that cheaper station instead, and when nothing cheaper is in reach, every extra
gallon bought here replaces a more expensive gallon later. This is the known result for a fixed
route (Khuller, Malekian & Mestre, *To fill or not to fill*, 2007). It runs in O(n·k) for n
stations and k stations per tank, which is instant for a few hundred candidates.
Rejected: a dynamic program over discretized fuel levels. It gives the same answer on a fixed route
and is slower and harder to explain.

**5.2 Ignore a station when a cheaper one is within 25 miles (`STOP_CLUSTER_MILES`).**
Pure greedy is optimal on price but makes silly stops, like buying 0.2 gallons to reach a station
two miles ahead that is one cent cheaper. Real drivers lose more in time than they save. Filter: a
station is kept only if no station within 25 route-miles (either side) is cheaper. Measured on Los
Angeles -> New York: 17 stops become 13, and the cost goes from $867.83 to $868.14 (+$0.31). If the
filter ever makes the trip impossible (it removed the only station bridging a gap), the planner
reruns with all stations, so the filter can never cause a failure.

**5.3 Starting fuel: empty tank, with a reserve bought back at the first stop.**
Options considered:
- *Full tank, already paid*: trips under 500 miles would report $0, which reads as a bug and
  ignores "total money spent on fuel".
- *Empty tank, strictly*: the truck could not move unless a station is at mile 0.
- *Chosen*: the tank starts empty. The truck has just enough reserve to reach the cheapest station
  within the first 30 miles (`FIRST_STOP_WINDOW_MILES`), or the first station on the route if none
  is that close, and it buys that reserve back there.

Result: the total cost always covers every mile driven (total gallons = distance / 10), which is
the most literal reading of "total money spent on fuel assuming 10 mpg". The assumption is spelled
out in every response (`assumptions.starting_fuel`).

**5.4 Unreachable gaps are an explicit error.**
If no station is within 500 miles at some point, the API returns 422 with the mile where the plan
breaks, instead of inventing a stop.

**5.5 Not modelled (documented limits).**
Detour miles to off-route stations, fuel left at arrival (the plan ends with an empty tank), price
changes over time, and truck-specific restrictions. California has only 16 stations in the data,
so trips starting there first stop in Nevada or Arizona.

## 6. Speed

**6.1 Three cache layers (Django cache: Redis in Docker, in-memory locally, 24 h).**
- Route by rounded coordinates: a different corridor value reuses the route.
- Nominatim result by normalized text.
- Final plan by trip + settings: a repeated request is about 2 ms with 0 external calls, and the
  response says `"cached": true`.

Cache keys include the vehicle settings (range, mpg, cluster window), so changing configuration
never serves a stale plan. Keys are versioned (`v1`) so a format change can invalidate them.

**6.2 Smaller geometry in the response.**
Vertices closer than 0.5 mile to the previous kept one are dropped for display (a cross-country
response drops to roughly 100 KB). The full geometry is still used for matching
stations.

**6.3 Where the time goes.**
Cold request: 0.7–1.5 s, almost entirely the OSRM call. Own computation: about 15 ms. The station
index loads once per worker process, on its first request (32 ms).

## 7. API design

**7.1 Response shape.** `summary` (the totals the task asks for), `fuel_stops` (each with price,
gallons, cost, mile marker, distance from the route and fuel on arrival, so every number can be
checked), `route` as a GeoJSON Feature (works directly with Leaflet, Mapbox, geojson.io),
`assumptions` (range, mpg, tank, corridor, starting fuel), `meta` (cache hit, external calls,
time) and `map_url`.

**7.2 "Return a map".** The JSON carries GeoJSON for any client, and `map_url` opens a Leaflet +
OpenStreetMap page that draws the route and the numbered stops. The page reuses the cached plan,
so it costs no extra API call.

**7.3 Error codes.** 400: invalid input or a place outside the USA. 422: valid input but no
drivable route, or a gap longer than the range. 502: the free external service failed or timed
out (15 s timeout). Each error comes with a readable `error` message.

## 8. Code organization and quality

**8.1 Thin views, logic in `services/`.** `geocoding`, `routing`, `station_index`, `optimizer`
and `planner` each do one thing. `optimizer.py` is pure Python with no Django imports, so the core
algorithm is unit-tested in isolation.

**8.2 Tests (pytest, 33 tests, no network).** They cover the optimizer (partial fill vs full tank,
skipping expensive stations, impossible gaps, the cluster filter and its fallback), geometry and
the KD-tree matching, geocoding (local, coordinates, mocked Nominatim with caching) and the API
end to end with a mocked OSRM (happy path, cache hit with 0 calls, POST, 400/422/502, map page,
health).

**8.3 Configuration by environment variables**, with defaults in `config/settings.py`, so the same
image runs locally, in tests and in Docker.

**8.4 Tooling.** uv (lockfile for reproducible installs, `requirements.txt` exported for pip
users), ruff for lint and format, Docker + docker-compose with Redis (the company's stack).

## 9. What I would do next in production

- Self-host OSRM (or use a paid routing API) instead of the public demo server.
- Geocode stations to the exact exit with a paid geocoder or OSM highway-exit data, then tighten
  the corridor.
- Add detour cost to the plan (price plus extra miles) and a configurable starting fuel level.
- Refresh fuel prices on a schedule (management command + cron/Celery beat) and invalidate cached
  plans when prices change.
- Rate limiting and an API key for the public endpoint; PostgreSQL instead of SQLite.
