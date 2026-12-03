#!/usr/bin/env bash
set -e

if [ "$#" -gt 0 ]; then
    exec "$@"
fi

echo "[Backend Entrypoint] Waiting for PostgreSQL at ${POSTGRES_HOST:-db}:${POSTGRES_PORT:-5432}..."
python - <<'PY'
import os, time, psycopg

host = os.getenv("POSTGRES_HOST", "db")
port = int(os.getenv("POSTGRES_PORT", "5432"))
user = os.getenv("POSTGRES_USER", "tsetmc_user")
password = os.environ["POSTGRES_PASSWORD"]
dbname = os.getenv("POSTGRES_DB", "tsetmc_options")

for attempt in range(30):
    try:
        with psycopg.connect(host=host, port=port, user=user, password=password, dbname=dbname, connect_timeout=3):
            print("[Backend Entrypoint] PostgreSQL is ready.")
            break
    except Exception as exc:
        print(f"[Backend Entrypoint] Waiting for DB ({attempt + 1}/30): {exc}")
        time.sleep(2)
else:
    raise RuntimeError("Could not connect to PostgreSQL after 30 attempts.")
PY

echo "[Backend Entrypoint] Applying committed Django database migrations..."
python manage.py migrate --noinput

AUTO_RESTORE_LOWER="$(echo "${AUTO_RESTORE_SNAPSHOT:-True}" | tr '[:upper:]' '[:lower:]')"
if [ "${AUTO_RESTORE_LOWER}" = "true" ] || [ "${AUTO_RESTORE_LOWER}" = "1" ] || [ "${AUTO_RESTORE_LOWER}" = "yes" ]; then
    echo "[Backend Entrypoint] Checking portable project snapshot (restore if DB empty)..."
    python manage.py market_snapshot restore --if-empty
fi

echo "[Backend Entrypoint] Seeding canonical 25 underlying stocks..."
python manage.py seed_platform --underlyings-only

AUTO_SEED_LOWER="$(echo "${AUTO_SEED_FIXTURE:-False}" | tr '[:upper:]' '[:lower:]')"
if [ "${AUTO_SEED_LOWER}" = "true" ] || [ "${AUTO_SEED_LOWER}" = "1" ] || [ "${AUTO_SEED_LOWER}" = "yes" ]; then
    echo "[Backend Entrypoint] Running idempotent seed_platform fixture & ETL pipeline..."
    python manage.py seed_platform
else
    echo "[Backend Entrypoint] AUTO_SEED_FIXTURE=False -> Live incremental online mode enabled."
fi

echo "[Backend Entrypoint] Collecting static files..."
python manage.py collectstatic --noinput

echo "[Backend Entrypoint] Starting Gunicorn API server on 0.0.0.0:8000..."
exec gunicorn config.wsgi:application \
    --bind 0.0.0.0:8000 \
    --workers 3 \
    --timeout 120 \
    --access-logfile - \
    --error-logfile -
