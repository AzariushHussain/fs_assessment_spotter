# Weather-Aware Truck Routing

A React and Django app for comparing truck routes using weather, load weight, and travel time.

## Local development

With Docker and Compose running, start both services from the repository root.

```sh
docker compose up --build
```

Open [the app](http://127.0.0.1:5173) and use **Compare routes** to plan a trip. Live route comparisons require the TomTom key configured below. The page shows **API connected** once Django responds to [the health check](http://127.0.0.1:5173/api/health/).

Rerun the build command after source or dependency changes. Stop both services with `docker compose down`.

Run the API test and build the React bundle with the same dependencies used by the containers.

```sh
docker compose run --rm backend uv run --no-sync python manage.py test
docker compose run --rm --no-deps frontend npm run build
```

## Deploy on Render

Create a Docker Web Service from the GitHub repository. Select the `master` branch, leave Root Directory blank, and use `./Dockerfile` for Dockerfile Path. The root image builds React and serves it with WhiteNoise alongside the Django API on Gunicorn. Gunicorn listens on Render's `PORT`, and the app uses `/api/health/` as its health check path.

Set `TOMTOM_API_KEY` and a generated `DJANGO_SECRET_KEY` in the Render dashboard. Render supplies the public hostname through `RENDER_EXTERNAL_HOSTNAME`. If you add a custom domain, include it in the comma-separated `DJANGO_ALLOWED_HOSTS` setting.

Render's Free instance uses temporary storage for Django's SQLite database. Route comparisons don't save trips to the database, so the demo can run without a separate database service.

## Project structure

- `backend/config/` holds Django settings and the root URL configuration. API endpoints live in `backend/api/`. uv manages Python 3.12 dependencies with `pyproject.toml` and `uv.lock`.
- `frontend/src/` holds the React interface in JavaScript and JSX. npm installs frontend dependencies from `package-lock.json`.
- `compose.yaml` runs the two development services. Vite proxies browser requests under `/api/` to Django on the Compose network, so the browser only needs one address. The frontend starts after Django passes its health check.

## Django scaffold

The backend was created with Django's standard commands. These are the commands for a fresh backend directory after installing its dependencies with uv.

```sh
uv run django-admin startproject config .
uv run python manage.py startapp api
```

`startproject` generates the settings, root URL configuration, and WSGI and ASGI entry points. `startapp` generates the app configuration and the modules for models, migrations, views, and tests. The project registers the `api` app, includes its routes under `/api/`, and adds a JSON health endpoint with a test.

The settings read the secret key, debug flag, allowed hosts, and optional SQLite path from environment variables. The Docker backend applies Django's built-in migrations before starting, and Compose keeps the development SQLite database in a named volume so it survives rebuilds.

## Weather risk and route recommendation

The backend scores each checkpoint using wind in mph, rain and snow in inches per hour, and load weight in pounds. Each condition gets a risk level. The load rules can raise the wind level, and the highest of the three levels becomes the checkpoint risk.

| Condition | Low | Moderate | High | Severe | No Travel |
| --- | --- | --- | --- | --- | --- |
| Wind (mph) | <25 | 25 to <35 | 35 to <45 | 45 to <55 | ≥55 |
| Rain (in/hr) | <0.10 | 0.10 to <0.25 | 0.25 to <0.50 | 0.50 through 1.00 | >1.00 |
| Snow (in/hr) | <0.5 | 0.5 to <1.0 | 1.0 to <2.0 | 2.0 through 3.0 | >3.0 |

Wind at or above 55 mph is No Travel at any load. Loads strictly above 30,000 lb raise Severe wind to No Travel. Loads strictly above 40,000 lb raise High wind to Severe. Each load rule uses the original wind band, so 35 mph with a 45,000 lb load is Severe.

Routes use ordered checkpoints from mile 0 to the destination. Each segment takes the higher risk of its two endpoints and contributes its actual length to that risk level. Average risk uses scores from 0 for Low to 4 for No Travel. The calculation multiplies each score by its miles, adds those totals, then divides by route length.

Routes with a No Travel checkpoint are ineligible for recommendation. Among eligible routes, the backend compares these values in order.

1. Fewest Severe miles
2. Fewest High miles
3. Lowest distance-weighted average risk
4. Shortest travel time

Exact ties keep the original route order. When every route is ineligible, the result has no recommendation. The risk module accepts checkpoint weather directly so its rules can be tested independently of the providers.

## TomTom geocoding and truck routes

Create a [TomTom account](https://my.tomtom.com/) on its [Start building plan](https://docs.tomtom.com/pricing), which requires no payment card. Copy `.env.example` to `.env` at the project root and set `TOMTOM_API_KEY` to your key from **API & SDK Keys**. Compose passes the key to Django. The local `.env` file is ignored by Git.

Run the key check from the project root.

```sh
docker compose run --rm --no-deps --build backend uv run --no-sync python manage.py check_tomtom
```

The command looks up Portland and Seattle and requests a sample truck route for an hour from now. It reports missing configuration, denied access, provider failures, or success without displaying the key. Django's regular health endpoint still checks that Django is running.

`GET /api/routes/` takes `origin` and `destination` as address or place text, and `departure_time` as an ISO 8601 timestamp with a timezone offset. Set `checkpoint_interval_miles` to `10`, `25`, or `50`. The default is `25`. From PowerShell, try the endpoint through the frontend's local proxy.

```powershell
$departure = (Get-Date).ToUniversalTime().AddHours(2).ToString("o")
$query = @(
    "--data-urlencode", "origin=Portland, OR",
    "--data-urlencode", "destination=Seattle, WA",
    "--data-urlencode", "departure_time=$departure",
    "--data-urlencode", "checkpoint_interval_miles=25",
    "--data-urlencode", "load_lb=30000",
    "--data-urlencode", "include_forecast=1"
)
curl.exe --get http://127.0.0.1:5173/api/routes/ @query
```

Django resolves both locations through TomTom Geocoding and uses the preferred road access point when available. It sends those coordinates and the departure time to TomTom Routing v1 in commercial truck mode, requesting the primary route and two alternatives. The request uses general commercial truck access rules. Applying restrictions for a specific truck also requires its total vehicle weight and dimensions.

Each returned option includes a route ID for that response, distance in miles, travel time in minutes, and a GeoJSON LineString in longitude/latitude order. Django joins overlapping leg endpoints, removes duplicate shapes, and excludes routes where TomTom flags a section as unavailable to the requested travel mode. A successful response can contain zero to three options.

### Checkpoint placement and arrival times

Each route includes a `checkpoints` array with cumulative `mile`, `longitude`, `latitude`, and a UTC `eta` for each point. The array starts at mile 0 and ends at the actual route distance. A 60-mile route with a 25-mile interval has checkpoints at miles 0, 25, 50, and 60.

Django requests TomTom's cumulative distance and elapsed time along the route. It interpolates between those points using the distances along the road shape. `checkpoint_timing` is `tomtom_progress` when those values are usable. If progress is missing or inconsistent, Django places checkpoints along the same shape and estimates times in proportion to distance using the route totals. That estimate is labeled `distance_proportional`.

### Forecasts and scored routes

Include `load_lb` as a finite, nonnegative cargo weight in pounds to request weather scoring. With the parameter omitted, the endpoint returns route geometry and checkpoint ETAs.

Django batches checkpoint locations through the [Open-Meteo Forecast API](https://open-meteo.com/en/docs) in UTC. For wind, it interpolates between the hourly readings around each ETA. Rain and showers are added together before conversion from millimeters to inches. Snowfall is converted from centimeters to inches. Both precipitation amounts come from the hour containing the ETA. Open-Meteo labels that amount with the timestamp at the end of the hour.

Each scored checkpoint has a `weather` object and a `risk` level. When a forecast is unavailable, both fields are `null` for that checkpoint. Routes with complete weather have a `risk_summary` with miles by risk level, a distance-weighted average risk, and a recommendation eligibility flag. Incomplete routes keep their geometry and available checkpoint scores. Their `weather_status` is `incomplete`, and their `risk_summary` is `null`. The response returns `recommended_route_id` when a complete, eligible route wins, or `null` when none qualify.

The endpoint returns `400` for invalid input, `404` for an unresolved place, `503` when the TomTom key is missing, and `502` for an upstream failure. The backend tests exercise these responses and check that the key stays out of the response.

## Trip planner and route map

The React form sends the trip details to `/api/routes/`. It displays departure times in the browser's local time zone and sends the selected time to Django in UTC. The planner requests `weather_source=browser`, downloads the prepared Open-Meteo batches directly from the browser, and sends the results with a short-lived signed trip plan to `POST /api/routes/weather/`. Django applies the same weather rules and ranking as the server-side API. The backend still handles TomTom requests and keeps its API key out of the browser.

MapLibre draws all routes and color-coded checkpoints over the [OpenFreeMap](https://openfreemap.org/) basemap. Click a route or its summary to select it. Click a checkpoint on the map to see the ETA, risk, and weather readings. The selected route also has a checkpoint table and a breakdown of risk miles. A route with incomplete weather remains visible and shows which checkpoints have forecasts.

### 0–48 hour forecast heatmap

The trip form requests `include_forecast=1` with the cargo weight. The response contains the current UTC forecast hour as `forecast.start_time` and 49 values per corridor point, indexed from +0 to +48 hours. The points follow all route shapes, using approximately 10-mile spacing with an even cap of 60 locations per route for long trips.

Heatmap samples share the Open-Meteo batches used for checkpoint ETAs. Each sample uses the same weather and load rules to produce a score from 0 to 4, or `null` when weather is unavailable. MapLibre shades the corridor with the existing risk colors and leaves missing samples unshaded. The slider switches between the loaded hours and displays the selected time in the browser's local time zone. Checkpoint markers and route recommendations continue to use the weather at the respective arrival times.

## Review milestones

1. Docker development setup and frontend-to-API health check.
2. Weather and load risk rules, distance-based risk summaries, and route ranking.
3. Geocoding, three route options, checkpoint ETAs at 10, 25, or 50 mile intervals, and weather forecasts.
4. Trip form, route map and summaries, and the 0–48 hour heatmap slider.
5. Hosted application, GitHub repository, and 5–10 minute Loom walkthrough.

Each change is committed after review. The current Compose setup uses Django and Vite development servers. Deployment setup belongs to the final milestone.
