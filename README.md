# Weather-Aware Truck Routing

A React and Django app for comparing truck routes using weather, load weight, and travel time.

## Local development

With Docker and Compose running, start both services from the repository root.

```sh
docker compose up --build
```

Open [the app](http://127.0.0.1:5173). The page should show **API connected**. To check the JSON response directly, open [the health endpoint](http://127.0.0.1:5173/api/health/).

Rerun the build command after source or dependency changes. Stop both services with `docker compose down`.

Run the API test and build the React bundle with the same dependencies used by the containers.

```sh
docker compose run --rm backend uv run --no-sync python manage.py test
docker compose run --rm --no-deps frontend npm run build
```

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

## Review milestones

1. Docker development setup and frontend-to-API health check.
2. Weather and load risk rules, distance-based risk summaries, and route ranking.
3. Geocoding, three route options, checkpoint ETAs at 10, 25, or 50 mile intervals, and weather forecasts.
4. Trip form, route map and summaries, and the 0–48 hour heatmap slider.
5. Hosted application, GitHub repository, and 5–10 minute Loom walkthrough.

Each change is committed after review. The current Compose setup uses Django and Vite development servers. Deployment setup belongs to the final milestone.
