#!/bin/sh
set -e

# Wait for Postgres (up to ~60 s).
python - <<'PY'
import os, sys, time
import environ, psycopg
url = environ.Env.db_url_config(os.environ["DATABASE_URL"])
for i in range(60):
    try:
        psycopg.connect(host=url["HOST"], port=url["PORT"] or 5432, user=url["USER"],
                        password=url["PASSWORD"], dbname=url["NAME"], connect_timeout=2).close()
        break
    except Exception:
        time.sleep(1)
else:
    sys.exit("database not reachable")
PY

if [ "${MIGRATE_ON_START:-true}" = "true" ]; then
  python manage.py migrate --noinput
fi
if [ "${SEED_ON_START:-true}" = "true" ]; then
  python manage.py seed_recipes        # idempotent
fi

exec "$@"
