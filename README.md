# Fuel Stop Planner

A Django API that takes a start and finish anywhere in the USA and returns the driving route,
where to buy fuel along it, and what the trip costs in fuel.

- 500-mile tank, 10 mpg (both in settings)
- Prices from the supplied OPIS truck-stop CSV
- One call to a free routing API (OSRM) per new start and finish pair; zero for a trip already
  planned, or the same trip with a different `stop_penalty`
- A map page for every plan, plus a Postman collection that draws the map in the Visualize tab

## Quick start

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python manage.py migrate
python manage.py import_fuel_prices
python manage.py runserver
```

Or with Docker. Migrations and the price import run on start, and stored plans live in a
volume so they survive restarts:

```bash
docker compose up --build
```

The API listens on port 8000. If something else already uses it, pick another port with
`PORT=8010 docker compose up --build`.

Without Compose: `docker build -t fuel-stop-planner . && docker run --rm -p 8000:8000 fuel-stop-planner`.

Import `postman/fuel-stop-planner.postman_collection.json` and run the requests. They use a
`baseUrl` collection variable, `http://localhost:8000` by default.

## API

`POST /api/v1/plans/` (or `GET` with the same fields as query parameters)

```json
{"origin": "Chicago, IL", "destination": "Houston, TX"}
```

`origin` and `destination` accept `"City, ST"`, `"City, State"` (a trailing `, USA` is fine), `"lat,lng"` or
`{"lat": .., "lng": ..}` (the object form is POST only). State names and case don't matter:
`"chicago, illinois"` is the same trip. `stop_penalty` is optional (dollars, 0 to 100,
default 0, which gives the cheapest fuel plan), see below.

Response, trimmed (stations also carry `opis_id` and `location`; for the start they are inside
`priced_from`):

```json
{
  "plan_id": "31e1bd11...",
  "origin": "Chicago, IL",
  "destination": "Houston, TX",
  "route": {
    "distance_miles": 1083.1,
    "duration_hours": 19.82,
    "geometry": {"type": "LineString", "coordinates": [[-87.68, 41.84], "..."]},
    "map_url": "http://localhost:8000/plans/31e1bd11.../map/"
  },
  "fuel_stops": [
    {"type": "start", "route_mile": 0, "price_per_gallon": "3.079", "gallons": 8.24, "cost": "25.37",
     "priced_from": {"name": "QUIKTRIP #7205", "city": "Lansing", "state": "IL", "distance_miles": 20.1,
                     "estimated": false}},
    {"type": "station", "name": "FREDS FUEL AND FOOD #2", "city": "Gilman", "state": "IL",
     "route_mile": 82.3, "detour_miles": 0.3, "price_per_gallon": "3.049", "gallons": 23.07, "cost": "70.33"},
    {"type": "station", "name": "HUCKS FOOD & FUEL #379", "city": "Marion", "state": "IL",
     "route_mile": 313.0, "detour_miles": 1.0, "price_per_gallon": "2.929", "gallons": 47.52, "cost": "139.19"},
    {"type": "station", "name": "RACETRAC #2641", "city": "Texarkana", "state": "TX",
     "route_mile": 788.2, "detour_miles": 0.5, "price_per_gallon": "2.857", "gallons": 7.2, "cost": "20.56"},
    {"type": "station", "name": "CEFCO #1117", "city": "Marshall", "state": "TX",
     "route_mile": 860.1, "detour_miles": 0.2, "price_per_gallon": "2.832", "gallons": 22.29, "cost": "63.13"}
  ],
  "summary": {"total_gallons": 108.31, "total_cost": "318.58", "cheapest_possible_cost": "317.75",
              "stop_count": 4, "stop_penalty": 0.0, "mpg": 10.0, "tank_range_miles": 500},
  "meta": {"routing_calls": 1, "cached": false, "elapsed_ms": 1059.0,
           "timings_ms": {"routing": 988.2, "planning": 62.3}}
}
```

Other endpoints: `GET /api/v1/plans/<plan_id>/`, `GET /plans/<plan_id>/map/` and `GET /health/`.
The plan endpoints are versioned under `/api/v1/`; the map page and health check are not part
of the versioned API.

`route.map_url` opens a Leaflet map of the stored plan: the route, each fuel stop and the cost
summary. Clicking a stop in the list zooms to it.

![Chicago, IL to Houston, TX: route, four fuel stops and the cost summary](docs/map-chicago-houston.png)

API errors use one shape, `{"error": {"code": "...", "message": "..."}}`:

| Status | Code | When |
|---|---|---|---|
| 400 | `invalid_input` | missing field, bad `stop_penalty` |
| 400 | `parse_error` | body is not valid JSON |
| 400 | `unknown_location` | place not found, several places share the name, or outside the USA |
| 400 | `ambiguous_location` | a bare city name that exists in several states |
| 400 | `same_location` | origin and destination are the same |
| 404 | `not_found` | unknown plan id or unknown URL (with `DEBUG` off) |
| 405 | `method_not_allowed` | e.g. `DELETE` on `/api/v1/plans/` |
| 413 | `too_large` | body over 2.5 MB |
| 415 | `unsupported_media_type` | body is not JSON |
| 422 | `no_route` | OSRM has no drivable route |
| 422 | `no_fuel_coverage` | a stretch longer than the tank range has no station, or no station is within 500 miles of the start (Hawaii, Alaska) |
| 429 | `throttled` | more than `PLAN_RATE_LIMIT` plan requests from one IP (default 60 a minute) in one worker process, with `Retry-After` |
| 500 | `internal_error` | anything unexpected (logged) |
| 502 | `routing_unavailable` | OSRM timed out or failed |
| 503 | `no_station_data` | the server has no fuel prices loaded |

## How it works

### Data import

`import_fuel_prices` reads the CSV, drops the Canadian rows, keeps the lowest price for each
OPIS ID that appears more than once, and stores each station with coordinates. Each import
records a hash of the CSV and the place files. The hash is part of the plan id, so after new
prices or better geocoding the same request gets a new plan instead of a stale one.

### Place lookup

The CSV has no coordinates, so city names are matched offline against the US Census Gazetteer
(places, towns and townships), plus a small alias file for unincorporated truck-stop towns the
Census does not list. When a state has several places with the same name far apart (Liberty,
PA has two boroughs 170 miles apart), the name is not guessed: the alias file settles it, with
each such alias checked by hand against the station's highway exit in the CSV (the Liberty station is
on US-15, so it is the Tioga County one). Without an alias the station is left out. A bare city
name prefers a city over a census-designated place of the same name elsewhere, so
"New York" is New York, NY. 6,625 of the 6,626 US stations are placed. User input goes through
the same lookup, so geocoding needs no external call. Coordinates are checked against the Census
national boundary.

### Routing

One OSRM request with the full route geometry. Nothing else in a request leaves the process.
The route is stored by its start and finish, so asking for the same trip with another
`stop_penalty`, or after new prices are loaded, plans again without calling OSRM.

### Corridor

The route is densified to at most one mile between points and put in a k-d tree. Every station
within 10 miles of the road is a candidate, with its mile marker and its distance off the road.

### Optimizer

Dynamic programming over (station, fuel in tank) in tenth-of-a-mile steps. It finds the cheapest
way to finish with the tank never empty or over capacity, counting each stop's fixed cost:
`stop_penalty` plus the fuel to drive to the station and back. Each arrival keeps 0.1 mile in
reserve so rounding can't leave the tank empty or overfill it; in practice a leg of up to 499.9
miles is planned. A stop that only tops up that reserve (0.2 mile of fuel or less) is dropped
when skipping it is cheaper. With no stop penalty the plan is within about a cent per stop of
the exact optimum; `tests/test_optimizer.py` checks this against a reference solver on random
routes.

By default (`stop_penalty` 0) the plan is the cheapest way to fuel the trip, counting the fuel
burned driving off the road to each station. `cheapest_possible_cost` is the floor: the same
search with no detour cost either, so it is the least the fuel itself could cost on this route,
and the plan sits a little above it (Chicago to Houston: $318.58 against $317.75).

Cheapest can mean frequent small top-ups wherever fuel is cheaper (Boston to San Diego is 13
stops at penalty 0, some under 30 miles apart). A driver who would rather stop less
can set `stop_penalty`, a dollar cost per stop: Atlanta to Denver is 5 stops for $401.11 at 0
and 2 stops for $421.53 at 25. Planning takes
about 60 ms for 1,000 miles and 165 ms for 3,000 miles after the routing call.

## Assumptions

- The tank is empty at the start and end. Fuel for the first leg is bought at the start and
  priced at the cheapest station in the first 15 miles of the route, otherwise at the nearest
  station. If that station is more than 75 miles away the price is an estimate and
  `priced_from.estimated` is `true`. If nothing is within 500 miles the request is refused
  before calling OSRM.
- Station locations are city-level, because the CSV has no coordinates or ZIP codes.
- Detour distance changes which station is picked, but is not added to the gallons or cost.
- `price_per_gallon` is shown to 3 decimals, but costs use the full CSV price (up to 8 decimals).
- Per-stop gallons and costs are rounded for display; `total_cost` is the sum of the rounded
  stop costs and `total_gallons` is the trip distance divided by mpg.
- The CSV has no stations in Alaska, Hawaii or DC. DC trips use nearby VA and MD stations.
- California has only 8 stations in the data, all in the southeast (Imperial and Coachella
  valleys and Jacumba). Trips from Los Angeles
  or San Francisco work with an estimated start price, but routes that cross more than 500
  miles of California with no priced station (Portland to Phoenix on I-5, Sacramento to Las
  Vegas) return `no_fuel_coverage` with the gap's mile markers.
- Some routes between two US points pass through Canada (Maine to Michigan); OSRM picks them and
  the plan follows.
- OSRM's public server is a demo service with no SLA. Set `OSRM_URL` to use your own.

## Measured

On a laptop, against the public OSRM server:

| Trip | Miles | Stops | Fuel cost | New plan (OSRM + planning) | Repeat | Gzipped size |
|---|---|---|---|---|---|---|
| Chicago to Houston | 1,083 | 4 | $318.58 | 1.06 s (0.99 + 0.06) | 3 ms | 4 KB |
| New York to Los Angeles | 2,811 | 9 | $857.17 | 1.41 s (1.25 + 0.15) | 5 ms | 11 KB |
| Boston to San Diego | 3,050 | 13 | $955.64 | 1.32 s (1.15 + 0.16) | 6 ms | 13 KB |

Almost all of the first-call time is the OSRM request, which varied between 0.7 and 2.9 s
across runs on the public server. OSRM can also return a slightly different route over time,
which changes the miles and cost, and gives a new plan. The same trip with a different
`stop_penalty` reuses the stored route: about 80 to 170 ms with no OSRM call.

## Configuration

Settings come from environment variables; `.env.example` lists the common ones. The app does not
read a `.env` file itself. `docker compose` passes `.env` into the container if it exists (copy
`.env.example` to `.env`), except `DEBUG`, which compose always keeps off.
Variables: `DEBUG`, `SECRET_KEY`,
`ALLOWED_HOSTS`, `DATABASE_PATH`, `OSRM_URL`, `OSRM_TIMEOUT`, `STOP_PENALTY_USD` (0 to 100),
`CORRIDOR_MILES`, `FUEL_TANK_MILES`, `FUEL_MPG`, `PLAN_RATE_LIMIT` (e.g. `60/min`, empty to turn
off; counted per worker process), `WARM_START` (load the place index before gunicorn forks), and
for Docker `PORT` (host port, default 8000) and `WEB_CONCURRENCY` (gunicorn workers, default 3).

## Tests

```bash
pytest
ruff check . && ruff format --check .
```

165 tests, no network: OSRM responses are replayed from a recorded fixture.
`tests/test_requirements.py` has one test per line of the brief (USA-only input, tank range,
CSV prices, 10 mpg cost, one routing call, the map page).

### Test cases to try by hand

With the server running, send these from Postman or curl. Most are in the collection, under the
name in the last column; cases 3, 5 and 13 use other trips there, and 21 and 23 are done by hand.

| # | Request | Expected | Postman |
|---|---|---|---|
| 1 | `Chicago, IL` to `Houston, TX` | 200, 1,083 mi, 4 stops (Gilman IL, Marion IL, Texarkana TX, Marshall TX), $318.58, `routing_calls: 1` | Chicago to Houston |
| 2 | The same request again | 200, same `plan_id`, `routing_calls: 0`, a few ms | Chicago to Houston (again, stored) |
| 3 | `GET /api/v1/plans/?origin=Chicago, IL&destination=Houston, TX` | 200, same plan as 1 | Query string form (Dallas to Phoenix) |
| 4 | `chicago, illinois` to `Houston, Texas`, or `Chicago, IL, USA` | 200, same plan as 1 | State names and a trailing USA |
| 5 | `{"lat": 41.8781, "lng": -87.6298}` to `"29.7604,-95.3698"` | 200, coordinates work like city names | Coordinates: Seattle to Miami |
| 6 | `Miami, FL` to `Orlando, FL` (232 mi) | 200, 0 stops, fuel bought at the start only | Short trip, no stops: Miami to Orlando |
| 7 | `New York, NY` to `Los Angeles, CA` | 200, 9 stops, $857.17, every leg under 500 mi | New York to Los Angeles |
| 8 | `Los Angeles, CA` to `New York, NY` | 200, `priced_from.estimated: true` (few CA stations) | Los Angeles to New York (estimated start price) |
| 9 | `Atlanta, GA` to `Denver, CO`, then again with `stop_penalty` 25 | 5 stops $401.11, then 2 stops $421.53; the second makes no routing call | Fewest dollars (stop_penalty 0), Fewer stops (stop_penalty 25) |
| 10 | `Washington, DC` to `Richmond, VA` | 200, start priced from a Maryland station | DC to Richmond (start priced in Maryland) |
| 11 | `Portland, OR` to `Phoenix, AZ` | 422 `no_fuel_coverage`, names the miles with no station | No stations for 500+ miles (central California) |
| 12 | `Honolulu, HI` to `Pearl City, HI` | 422 `no_fuel_coverage`, no routing call | No fuel data (Hawaii) |
| 13 | `Springfield` to `Houston, TX` | 400 `ambiguous_location`, lists the states | Ambiguous city |
| 14 | `Toronto, ON`, or `43.65,-79.38` | 400 `unknown_location` (outside the USA) | Outside the USA |
| 15 | `Chicago, IL` to `Chicago, IL` | 400 `same_location` | Same place |
| 16 | No `destination` | 400 `invalid_input` | Missing destination |
| 17 | `stop_penalty` 101 or `true` | 400 `invalid_input` | Penalty out of range (101) |
| 18 | Body `{bad` | 400 `parse_error` | Body is not valid JSON |
| 19 | Form-encoded body | 415 `unsupported_media_type` | Form body instead of JSON |
| 20 | `GET /api/v1/plans/doesnotexist/` | 404 `not_found` | Unknown plan id |
| 21 | Open `route.map_url` from case 1 | Map with the route and orange markers at the start and all four stops | - |
| 22 | `GET /health/` | `{"status": "ok", "stations": 6625}` | Health |
| 23 | More than 60 plan requests in a minute from one IP | 429 `throttled` with `Retry-After` (under Docker the count is per worker, so up to 180) | - |
| 24 | `GET /api/plans/` (no version prefix) | 404 `not_found` as JSON, pointing to `/api/v1/plans/` | Unknown endpoint (no version prefix) |

Every result above was checked against a running server. Live numbers depend on OSRM's route,
so miles and cost can move slightly over time.

## Data

- Fuel prices: the provided `fuel-prices-for-be-assessment.csv`.
- Places: [US Census Gazetteer files](https://www.census.gov/geographies/reference-files/time-series/geo/gazetteer-files.html)
  (public domain). `scripts/build_places.py` rebuilds `data/us_places.csv`.
- US boundary: Census cartographic boundary file (1:5M), rebuilt by `scripts/build_boundary.py`.
- Aliases: `data/place_aliases.csv`, geocoded once from OpenStreetMap Nominatim
  (© OpenStreetMap contributors, ODbL) by `scripts/geocode_missing.py`. Aliases for names shared
  by places far apart were then checked by hand against the station's highway exit.
- Routing: [OSRM](https://project-osrm.org/) on OpenStreetMap data.
  Map tiles load in the viewer's browser, not from the API.
