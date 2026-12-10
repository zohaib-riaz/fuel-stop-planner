# Fuel Stop Planner

A Django API that takes a start and finish anywhere in the USA and returns the driving route,
where to buy fuel along it, and what the trip costs in fuel.

- 500-mile tank, 10 mpg (both in settings)
- Prices from the supplied OPIS truck-stop CSV
- One call to a free routing API (OSRM) per new trip, zero for a trip already planned
- A map page for every plan, plus a Postman collection that draws the map in the Visualize tab

## Quick start

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python manage.py migrate
python manage.py import_fuel_prices
python manage.py runserver
```

Or with Docker (runs migrations and the import on start):

```bash
docker build -t fuel-stop-planner .
docker run --rm -p 8000:8000 fuel-stop-planner
```

Import `postman/fuel-stop-planner.postman_collection.json` and run the requests against
`http://localhost:8000`.

## API

`POST /api/v1/plans/` (or `GET` with the same fields as query parameters)

```json
{"origin": "Chicago, IL", "destination": "Houston, TX", "stop_penalty": 10}
```

`origin` and `destination` accept `"City, ST"`, `"City, State"`, `"lat,lng"` or
`{"lat": .., "lng": ..}`. `stop_penalty` is optional (dollars, 0–100, default 10), see below.

Response, trimmed:

```json
{
  "plan_id": "7226fef8...",
  "route": {
    "distance_miles": 1083.1,
    "duration_hours": 19.82,
    "geometry": {"type": "LineString", "coordinates": [[-87.68, 41.84], "..."]},
    "map_url": "http://localhost:8000/plans/7226fef8.../map/"
  },
  "fuel_stops": [
    {"type": "start", "route_mile": 0, "price_per_gallon": "3.079", "gallons": 31.4, "cost": "96.68",
     "priced_from": {"name": "QUIKTRIP #7205", "city": "Lansing", "state": "IL", "distance_miles": 7.8}},
    {"type": "station", "name": "HUCKS FOOD & FUEL #379", "city": "Marion", "state": "IL",
     "route_mile": 313.0, "detour_miles": 1.0, "price_per_gallon": "2.929", "gallons": 47.5, "cost": "139.12"},
    {"type": "station", "name": "RACETRAC #2641", "city": "Texarkana", "state": "TX",
     "route_mile": 788.2, "detour_miles": 0.5, "price_per_gallon": "2.857", "gallons": 29.41, "cost": "84.04"}
  ],
  "summary": {"total_gallons": 108.31, "total_cost": "319.84", "cheapest_possible_cost": "317.77",
              "stop_count": 2, "mpg": 10.0, "tank_range_miles": 500},
  "meta": {"routing_calls": 1, "cached": false, "elapsed_ms": 1226.9,
           "timings_ms": {"routing": 1185.0, "planning": 41.9}}
}
```

Other endpoints: `GET /api/v1/plans/<plan_id>/`, `GET /plans/<plan_id>/map/` and `GET /health/`.

Errors use one shape, `{"error": {"code": "...", "message": "..."}}`:

| Status | Code | When |
|---|---|---|
| 400 | `invalid_input` | missing field, bad `stop_penalty` |
| 400 | `unknown_location` | place not found, or outside the USA |
| 400 | `ambiguous_location` | a bare city name that exists in several states |
| 400 | `same_location` | origin and destination are the same |
| 404 | `not_found` | unknown plan id |
| 422 | `no_route` | OSRM has no drivable route |
| 422 | `no_fuel_coverage` | a stretch longer than the tank range has no station |
| 502 | `routing_unavailable` | OSRM timed out or failed |

## How it works

**Data import.** `import_fuel_prices` reads the CSV, drops the Canadian rows, keeps the lowest
price for each OPIS ID that appears more than once, and stores each station with coordinates.
Every import records the SHA-1 of the file. That hash is part of each plan's id, so new prices
mean new plans and an old plan is never served against changed prices.

**Place lookup.** The CSV has no coordinates, so city names are matched offline against the US
Census Gazetteer (places plus towns and townships), with a small alias file for unincorporated
truck-stop towns the Census does not list. 6,625 of 6,626 US stations are placed. User input
goes through the same lookup, so geocoding needs no external call.

**Routing.** One OSRM request with the full route geometry. Nothing else in a request leaves
the process.

**Corridor.** The route is densified to at most one mile between points and put in a k-d tree.
Every station within 10 miles of the road is a candidate, with its mile marker along the route
and its distance off the road.

**Optimizer.** Dynamic programming over (station, fuel in tank) in one-mile steps. It finds the
cheapest way to finish with the tank never empty or over capacity, counting each stop's fixed
cost: `stop_penalty` plus the fuel to drive to the station and back. With `stop_penalty` 0 the
answer is the minimum fuel spend, to within a few cents: every arrival keeps one mile in
reserve so whole-mile rounding can never leave the tank empty or overfill it.
The default of $10 trades a few cents for not stopping every 80 miles to top up. `cheapest_possible_cost` shows the zero-penalty figure for comparison.
A 3,000-mile trip takes about 40–130 ms after the routing call.

## Assumptions

- The tank is empty at the start and end. Fuel for the first leg is bought at the start, priced
  at the cheapest station in the first 15 miles of the route, or the nearest one within 75 miles.
- Station locations are city-level, because the CSV has no coordinates or ZIP codes.
- Detour distance changes which station is picked, but is not added to the gallons or cost.
- The CSV has no stations in Alaska, Hawaii or DC. DC trips use nearby VA and MD stations, and
  Hawaii trips return `no_fuel_coverage`.
- California has only 8 stations in the data, all in the Imperial Valley near the Mexican
  border. Routes through central or northern California (Los Angeles to San Francisco,
  Portland to Phoenix on I-5) have more than 500 miles without a priced station and return
  `no_fuel_coverage` naming the gap. The API does not make up prices to fill it.
- OSRM's public server is a demo service with no SLA. Set `OSRM_URL` to use your own.

## Measured

On a laptop, against the public OSRM server:

| Trip | Miles | Stops | Fuel cost | Response (new / repeat) | Gzipped size |
|---|---|---|---|---|---|
| Chicago → Houston | 1,083 | 2 | $319.84 | 1.2 s / 3 ms | 3.9 KB |
| New York → Los Angeles | 2,811 | 6 | $860.64 | 1.3 s / 4 ms | 11 KB |
| Boston → San Diego | 3,027 | 7 | $945.69 | 1.3 s / 4 ms | 12 KB |

Almost all of the first-call time is the OSRM request.

## Configuration

Settings come from the environment (see `.env.example`): `DEBUG`, `SECRET_KEY`,
`ALLOWED_HOSTS`, `DATABASE_PATH`, `OSRM_URL`, `OSRM_TIMEOUT`, `STOP_PENALTY_USD`, `CORRIDOR_MILES`,
`FUEL_TANK_MILES`, `FUEL_MPG`, and `WARM_START` (load the place index before gunicorn forks).

## Tests

```bash
pytest
ruff check . && ruff format --check .
```

The tests do not use the network. OSRM responses are replayed from a recorded fixture.

## Data

- Fuel prices: the provided `fuel-prices-for-be-assessment.csv`.
- Places: [US Census Gazetteer files](https://www.census.gov/geographies/reference-files/time-series/geo/gazetteer-files.html)
  (public domain). `scripts/build_places.py` rebuilds `data/us_places.csv`.
- Aliases: `data/place_aliases.csv`, geocoded once from OpenStreetMap Nominatim
  (© OpenStreetMap contributors, ODbL) by `scripts/geocode_missing.py`.
- Routing: [OSRM](https://project-osrm.org/) on OpenStreetMap data.
  Map tiles load in the viewer's browser, not from the API.
