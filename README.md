# Weather-Aware Truck Routing

A React + Django app that picks the safest of three routes for a truck, based on the weather the driver will actually meet, the load weight, and the travel time.

You enter an origin, a destination, a departure time and a load weight. The app gets three routes, checks the forecast at points along each one (at the time the truck should be there), scores the risk, recommends a route, and draws everything on a map with a 0 to 48 hour forecast heatmap.

- Live app: _add URL_
- Walkthrough video: _add Loom link_

## Stack

| | |
|---|---|
| Frontend | React 19, TypeScript, Vite, Leaflet (react-leaflet) |
| Backend | Django 6 and Django REST Framework, no database |
| Routing | OSRM (public demo server by default) |
| Weather | Open-Meteo hourly forecast, no API key needed |
| Geocoding | Photon for suggestions, optional Nominatim if you host one |
| Hosting | One Docker container: gunicorn serves the API and the built React app |

## Running it locally

You need Python 3.11+ and Node 20+.

```bash
# backend, http://localhost:8000
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
DJANGO_DEBUG=1 python manage.py runserver

# frontend, http://localhost:5173 (proxies /api to port 8000)
cd frontend
npm install
npm run dev
```

Tests and checks:

```bash
cd backend && DJANGO_DEBUG=1 python manage.py test      # 83 tests
cd frontend && npm test && npm run build                 # 15 tests, type check, production build
```

To run the production image locally:

```bash
docker build -t truck-router .
docker run -p 8000:8000 -e DJANGO_SECRET_KEY=change-me truck-router
```

## How a trip is analyzed

1. **Routes.** OSRM is asked for three alternatives. Routes that require a ferry are excluded because this planner does not model ferry schedules or truck transport by sea. On long trips OSRM often returns fewer alternatives, so I fill the gap with routes forced through a point beside the main route. Anything that nearly repeats an existing route, or is more than 60% longer, is thrown away. So a trip can come back with fewer than three routes if the road network really doesn't offer more.
2. **Checkpoints.** Each route gets a checkpoint at the start, every 10, 25 or 50 miles (your choice), and at the destination.
3. **ETAs.** The time the truck reaches a checkpoint comes from OSRM's per-segment durations, multiplied by 1.15 because OSRM's public profile is for cars.
4. **Weather.** The forecast is read at that checkpoint's ETA, not at departure. Wind uses the nearest hourly value. Rain and snow in Open-Meteo are totals for the hour before the timestamp, so I read the hour that ends after the ETA. Rain is `rain + showers`, in inches per hour.
5. **Risk.** The overall risk at a checkpoint is the worst of wind, rain and snow.
6. **Mileage.** Each checkpoint stands for the stretch of road halfway to its neighbours. Adding those stretches up gives the miles at each risk level for a route.
7. **Recommendation.** Routes are ranked as described below. Every card says why it ranked where it did.

### Risk rules

| | Low | Moderate | High | Severe | No Travel |
|---|---|---|---|---|---|
| Wind (mph) | under 25 | 25 to 34 | 35 to 44 | 45 to 54 | 55 and up |
| Rain (in/hr) | under 0.10 | 0.10 to 0.25 | 0.25 to 0.50 | 0.50 to 1.00 | over 1.00 |
| Snow (in/hr) | under 0.5 | 0.5 to 1.0 | 1.0 to 2.0 | 2.0 to 3.0 | over 3.0 |

Load rules, applied to wind:

- 55 mph or more is No Travel for any load.
- 45 to 54 mph with more than 30,000 lb is No Travel.
- 35 to 44 mph with more than 40,000 lb is at least Severe.

The table in the brief leaves small gaps (25 to 34, then 35 to 44), so I had to decide what happens to 34.6 mph. I used the lower bound of each band as the rule: a value is in a band once it reaches that band's lower bound. 34.6 mph is Moderate, 35 is High, and a value exactly on an edge lands in the more severe band. The top bands follow the brief literally (wind at or above 55, rain above 1.00, snow above 3.0). The boundaries are covered in `test_risk.py`.

### Recommendation order

The brief says to prefer fewest Severe miles, then fewest High miles, then lowest average risk, then shortest time. That is what the app does, compared in that order, with one addition at the front: **fewest No Travel miles**. Without it, a route with 50 miles of No Travel could beat one with 10 miles of Severe, which doesn't make sense for a driver.

"Average risk" is the mileage-weighted mean of the 0 to 4 risk level. Miles are compared to 0.1 mi and average risk to 0.01 so rounding noise can't decide a ranking.

### Heatmap

The server samples points along all three routes (at most 140, with nearby points shared between routes) and returns 49 hourly risk values for each point in one response. The slider then moves through those values in the browser, so dragging it doesn't make any requests.

The overlay is a small custom canvas layer (`frontend/src/map/RiskHeatLayer.ts`). Standard heatmap plugins colour by how many points are close together. This one blends the risk score of nearby points into a coarse grid and scales it up, so colour means risk. Clicking near the corridor shows the forecast at that spot and hour.

## API

| Method | Path | Notes |
|---|---|---|
| POST | `/api/analyze` | Body: `origin`, `destination`, `departure` (ISO time), `load_weight_lb`, `sample_interval_miles` (10, 25 or 50). A location is `{label, lat, lon}`, a `"lat,lon"` string, or a name that matches exactly one place. Returns the ranked routes with segments, checkpoints, metrics, summary and reason. |
| POST | `/api/heatmap` | Body: `points` as `[lat, lon]` pairs, `start`, `load_weight_lb`. Returns 49 hourly values per point. |
| GET | `/api/geocode?q=` | Location suggestions. |
| GET | `/api/health` | Used by the host's health check. |

Errors come back as `{"error": "...", "details": {...}}` with 400 for bad input, 422 for an unknown or ambiguous place, 429 when rate limited, and 502 when routing or weather is unavailable.

## Deploying

`render.yaml` is a Render blueprint for a free Docker web service. Push the repo to GitHub, create a Blueprint from it in Render, and set `DJANGO_ALLOWED_HOSTS` to the hostname Render gives you. Any host that runs Docker works the same way. Settings are listed in `.env.example`. Free Render instances sleep when idle, so the first request after a quiet period is slow.

## Things worth knowing

- **Routing quality.** OSRM's public server is a demo for light use, and it has no truck profile. There are no height, weight or hazmat restrictions, no traffic, and no driver rest breaks. For real use I would self-host OSRM or move `osrm.py` to a truck-aware provider. The rest of the app only needs the `RoutePath` it returns.
- **Weather limits.** Open-Meteo's free tier is meant for non-commercial use and is rate limited. A 10 mile spacing on a long trip is a few hundred locations, which is why requests are batched and cached for 30 minutes on a 0.1 degree grid (about 7 miles). Forecasts stop about 16 days out, so departure is limited to 12 days ahead to leave room for the trip and the 48 hour heatmap.
- **Gusts** are shown in checkpoint popups but risk uses sustained wind, as the brief's thresholds are wind speeds.
- **Missing weather data** fails the request with a clear error instead of being treated as calm weather. The exception is gusts, which don't affect risk.
- **Time zones.** Departure and ETAs use the browser's time zone, not the origin's.
- **Place names.** Typed place names are resolved to the best match when you submit, and the matched names are shown above the results. Picking a suggestion or typing `lat,lon` skips the lookup. The API is stricter: a bare name that matches several places is rejected.
- **Rate limiting** is per process, backed by local memory. Several workers or instances would need a shared cache such as Redis.

## Layout

```
backend/
  config/              settings, urls, wsgi
  routing/
    views.py, serializers.py, urls.py
    services/
      risk.py            thresholds and load rules
      geometry.py        distances, sampling, slicing, simplifying
      polyline.py        encoded polyline decoder (OSRM geometry)
      osrm.py            routing client, alternatives, road names
      weather.py         Open-Meteo client: batching, cache, ETA lookup
      analysis.py        checkpoints, ETAs, miles by risk level
      recommendation.py  ranking and the explanation text
      heatmap.py         corridor sampling and the 48 hour grid
      planner.py         ties it together and builds the response
      geocoding.py       suggestions and place lookup
    tests/               unit and API tests using fake routing and weather
frontend/src/
  App.tsx, api.ts, types.ts, tripValidation.ts
  components/            TripForm, PlaceInput, RouteList, MapView, ForecastSlider
  map/RiskHeatLayer.ts   the heatmap canvas layer
```
