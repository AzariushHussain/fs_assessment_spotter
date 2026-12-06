FROM node:24-slim AS frontend

WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.11.0 /uv /usr/local/bin/uv
WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --locked --no-dev --group production
COPY backend/ ./
COPY --from=frontend /frontend/dist ./frontend_dist

ENV PATH="/app/.venv/bin:$PATH" \
    DJANGO_SETTINGS_MODULE=config.production \
    DJANGO_SQLITE_PATH=/tmp/spotter.sqlite3 \
    PYTHONDONTWRITEBYTECODE=1
RUN DJANGO_SECRET_KEY=collectstatic-only python manage.py collectstatic --noinput

USER 65534:65534
EXPOSE 10000
CMD ["sh", "-c", "python manage.py migrate --noinput && exec gunicorn config.wsgi:application --bind 0.0.0.0:${PORT:-10000} --threads 4"]
