# SA7NI

*Ija menna w 4ou9 l benna*: a Tunisian recipe-sharing app with English, French and Arabic (RTL) support.

- `frontend/` is the original static site (vanilla JS, no build step), now wired to a real API.
- `backend/` is a Django 5.2 + Django REST Framework API using PostgreSQL, Redis and session authentication.

Accounts, recipes, photos, ratings, favorites, notifications, support messages and the translation cache all live on the server. The browser keeps only two UI preferences: language (`sa7ni_lang`) and dark mode (`sa7ni_night`).

```
.
├── frontend/              index.html, api.js, auth.js, script.js, i18n.js, style.css
├── backend/
│   ├── config/            settings/{base,dev,prod,test}.py, urls.py, wsgi.py
│   ├── core/              errors (JSON shape), permissions, throttles, image pipeline, client IP
│   ├── accounts/          custom User (email login, roles), auth endpoints, set_role command
│   ├── recipes/           Recipe, list/detail/CRUD/moderation, me/*, seed + legacy import
│   ├── social/            Rating, Favorite, atomic rating aggregates
│   ├── notifications/     Notification + list / mark-read / clear
│   ├── support/           SupportMessage (replaces mailto:)
│   ├── translations/      Translation cache + MyMemory proxy
│   ├── Dockerfile, gunicorn.conf.py, docker-entrypoint.sh
│   └── requirements/{base,dev}.txt   (all pinned)
├── deploy/nginx/          nginx config (HTTP + TLS example), security headers
├── docker-compose.yml
└── .env.example
```

## Quick start with Docker

```bash
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(64))"   # paste as DJANGO_SECRET_KEY
# set POSTGRES_PASSWORD; for plain-HTTP local testing also set:
#   DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1
#   DJANGO_CSRF_TRUSTED_ORIGINS=http://localhost:8080
#   SITE_URL=http://localhost:8080
#   DJANGO_SECURE_SSL_REDIRECT=false
docker compose up -d --build
docker compose exec web python manage.py createsuperuser
open http://localhost:8080
```

The stack has four services:

- `db`: Postgres 16.
- `redis`: Redis 7, used for cache and throttle counters.
- `web`: Django under gunicorn. Not published; only nginx can reach it.
- `nginx`: serves `frontend/` and `/media/`, and proxies `/api/`, `/admin/`, `/static/` and `/healthz`.

On start, `web` waits for Postgres, runs migrations and runs the idempotent seed (`MIGRATE_ON_START`, `SEED_ON_START`).

## Local development without Docker

```bash
cd backend
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements/dev.txt
cat > ../.env <<'EOF'
DJANGO_SECRET_KEY=dev-only-not-secret
DATABASE_URL=postgres://sa7ni:sa7ni@localhost:5432/sa7ni   # or sqlite:///db.sqlite3 for a quick try
TRANSLATION_PROVIDER=echo                                   # offline; use mymemory for real translations
EOF
python manage.py migrate
python manage.py seed_recipes
python manage.py createsuperuser
python manage.py runserver          # http://localhost:8000 serves the front-end AND /api (same origin)
```

`manage.py` uses `config.settings.dev`: `DEBUG=True`, HTTP-friendly cookies, console email, public API docs, and WhiteNoise serving `../frontend` at `/`. The red on-page JS error banner only appears when the server runs with `DEBUG=True`.

## Seeding

`python manage.py seed_recipes` loads the 18 original recipes from `backend/recipes/seed_data/recipes.json`. That file was extracted from the old `R`/`D` arrays and the `TITLES` translations.

- **Photos** go through the same image pipeline as uploads.
- **Ratings** keep the original fake baseline (e.g. 4.5 from 21 reviews); real ratings add on top.
- **Authors** become placeholder accounts that can't log in.

The command is idempotent; `--update` overwrites seeded recipes from the JSON.

## Admins

Admin rights come from the database (`is_staff` or `role=admin`), never from a hardcoded email list. An admin can edit any recipe, hide or unhide it (*Profile → Admin: hidden recipes*), and delete it.

```bash
python manage.py createsuperuser                          # Django admin + app admin
python manage.py set_role someone@example.com admin       # promote an existing user
python manage.py set_role someone@example.com admin --staff   # ...and give Django-admin access
python manage.py set_role someone@example.com member      # demote
```

The Django admin lives at `/admin/` (`DJANGO_ADMIN_URL`).

## API

Base path: `/api/v1/`. The OpenAPI schema is at **`/api/v1/schema/`** and Swagger UI at **`/api/v1/docs/`**. Both are admin-only in production unless `API_DOCS_PUBLIC=true`, and public in dev.

| Area | Endpoints |
|---|---|
| Auth | `GET auth/csrf/` · `POST auth/register/` · `POST auth/login/` · `POST auth/logout/` · `GET auth/me/` · `POST auth/password/change/` · `POST auth/password/reset/` · `POST auth/password/reset/confirm/` |
| Recipes | `GET recipes/?search=&category=&page=&page_size=` · `POST recipes/` (multipart) · `GET/PATCH/PUT/DELETE recipes/{uuid}/` |
| Social | `PUT/DELETE recipes/{uuid}/rating/` (`{"value":1..5}`) · `PUT/DELETE recipes/{uuid}/favorite/` |
| Moderation | `POST recipes/{uuid}/hide/` · `POST recipes/{uuid}/unhide/` · `GET recipes/?hidden=only` (admins) |
| Me | `GET me/recipes/` · `GET me/favorites/?search=` · `GET me/stats/` · `POST me/import/` (one-time legacy import) |
| Notifications | `GET notifications/` (includes `unread_count`) · `POST notifications/mark-all-read/` · `DELETE notifications/` |
| Translation | `POST translate/` `{"source":"fr\|en\|ar\|auto","target":"en\|fr\|ar","texts":[...]}` |
| Support | `POST support/` `{"message": "...", "language": "fr"}` |
| Misc | `GET config/` · `GET /healthz` |

Every error has the same shape:

```json
{"error": {"code": "validation_error", "message": "Invalid input.",
           "fields": {"title": [{"code": "blank", "message": "This field may not be blank."}]}}}
```

Other codes include `not_authenticated` (401), `permission_denied`, `csrf_failed` (403), `not_found`, `throttled` (429, with `retry_after`), `locked_out` (429) and `server_error` (500, never with internals). The front-end turns these into en/fr/ar messages.

**Calling the API by hand:** call `GET auth/csrf/` first, then send the `sa7ni_csrftoken` cookie value as the `X-CSRFToken` header on every POST/PUT/PATCH/DELETE (login and register included), with the session cookie.

## Design decisions

- **Session cookies, not JWT.** The front-end is served from the same origin, so an `HttpOnly; Secure; SameSite=Lax` session cookie plus Django's CSRF protection keeps every credential out of JavaScript and out of `localStorage`. It also needs no token refresh logic, and logout and password change kill sessions server-side. CSRF is enforced on the anonymous endpoints too (login, register, reset), which DRF doesn't do by default.
- **Ingredients and steps are validated JSON lists**, not child tables. A recipe is always read and written whole, order matters, and no query ever targets a single line. JSON keeps detail and list reads to one query, makes edits atomic, and saves two prefetches per request. The serializer enforces at most 60 items, at most 300 characters per ingredient and at most 2000 per step, strips control characters and drops empty lines.
- **Prep time and servings are short free text**, because the existing data is "25 min (cuisson 1 h 50, repos 1 h)" and "6 Personnes". The front-end still localises the units.
- **Rating aggregates** (`rating_sum`, `rating_count`, `rating_avg`) live on `Recipe`. They change in the same transaction as the `Rating` row, through a single `UPDATE … SET x = F(x) + …` whose right-hand sides read the old row values, so no update is lost under concurrency and reads never recompute anything. A race on the unique constraint is handled too.
- **Seed titles** keep their en/fr/ar translations in `title_i18n`, and the translations are dropped as soon as someone edits the title. This is the same rule the old `dispTitle` used.
- **Notifications** are stored as `type` + `payload` and rendered by the front-end in the reader's current language, capped at 30 per user as before.
- **Admin "delete" on someone else's recipe hides it** (reversible), which matches the old behaviour. Deleting your own recipe is permanent.
- **Legacy data:** old accounts lived only in one browser, so they can't be moved server-side, and users sign up again with the same email. On first login the app finds that browser's `sa7ni_mine/favs/rates:<email>` data and offers a one-time import. Old array indexes are mapped back to seed recipes and the user's own recipes, and photos are re-validated. The local copies, the old `sa7ni_users` list (with password hashes), the old session and the translation cache are then deleted from the browser.

## Security summary

| Area | What's in place |
|---|---|
| Passwords | Argon2. Django validators (min 8, not common, not numeric, not similar to email/name). Client-side hashing removed. |
| Sessions & CSRF | `HttpOnly`, `Secure`, `SameSite=Lax` session cookie. CSRF on every unsafe request including anonymous ones. Session key rotates on login. |
| Brute force | django-axes locks an (email, IP) pair after 5 failures for 15 min. DRF throttles: login, register, reset, password change, translate, support, upload, import, plus global anon/user rates. nginx `limit_req` on `/api/` and the auth endpoints. |
| Authorization | Object-level permissions: only the owner or an admin can edit or delete. Only admins can hide or unhide. Hidden recipes 404 for everyone else. |
| Uploads | Real type detected by Pillow from the bytes (JPEG/PNG/WebP/GIF only). 5 MB and 40 MP limits (decompression-bomb guard). Fully decoded and re-encoded to JPEG, so EXIF/GPS/ICC and trailing payloads are stripped. EXIF orientation applied. Resized to at most 1000 px. Random 32-hex filenames. nginx serves only `/media/recipes/YYYY/MM/<hex>.jpg` as `image/jpeg` with `nosniff`. |
| Headers | CSP with no inline scripts or styles and no `eval` (the front-end was refactored for this; only the Swagger page allows inline styles), plus `frame-ancestors 'none'`. X-Frame-Options DENY, nosniff, Referrer-Policy, COOP, Permissions-Policy, HSTS (preload). CORS isn't needed (same origin), so nothing is enabled. |
| Errors & logs | One JSON error shape. 500s never leak internals. No request bodies or passwords in logs (`sensitive_post_parameters`, custom gunicorn access log). |
| Secrets | Everything comes from env (`django-environ`). `prod.py` refuses to start with `DEBUG=True`, empty `ALLOWED_HOSTS` or a weak or placeholder `SECRET_KEY`. The translation provider email and key never leave the server. |

## Performance

- Every list uses `select_related("author")`. Tests pin each list endpoint to a constant 4 queries (session, user, count, page), whether it holds 3 or 23 recipes.
- Indexes: category, (author, created_at), created_at, (is_hidden, rating_avg, rating_count, created_at) for the "Popular" order, unique (user, recipe) for ratings and favorites, (user, created_at) for notifications, and a **pg_trgm GIN index** on the lower-cased search document (title, en/fr/ar titles, author). Search uses `LIKE '%term%'` plus trigram word similarity, so "chakchuka" finds "Chakchouka" and "كسكسي" finds the couscous recipes. SQLite falls back to substring search.
- The public recipe list is cached in Redis (falling back to local memory) under a version key that is bumped on any recipe, rating or visibility change. API responses carry an ETag (`ConditionalGetMiddleware`) and `Cache-Control: private, no-cache`, so revalidation returns a 304.
- Translations are cached in Redis and then in the DB. Batches of up to 80 lines are translated concurrently (4 threads), with chunking identical to the old front-end (450-byte chunks on sentence punctuation).
- WhiteNoise serves hashed, pre-compressed static files (gzip and brotli). nginx gzips the front-end and serves media directly with long cache headers.
- gunicorn uses `gthread` workers (2×CPU+1, capped at 9), 4 threads, `max_requests` recycling and a 30 s timeout.

## Tests

```bash
cd backend
pytest --cov                                                    # SQLite in memory
TEST_DATABASE_URL=postgres://user:pw@localhost/sa7ni pytest     # same suite on Postgres (trigram path)
ruff check .
DJANGO_SETTINGS_MODULE=config.settings.prod DJANGO_SECRET_KEY=... DJANGO_ALLOWED_HOSTS=example.com \
  DATABASE_URL=... python manage.py check --deploy
```

There are 122 tests and back-end coverage is 97%. They cover:

- auth, CSRF, lockout and throttling
- object permissions and moderation
- upload validation (fake images, SVG, PHP, BMP, oversize files, decompression bombs, EXIF stripping)
- rating aggregates, including the concurrency fallback
- query counts and cache/ETag behaviour
- the translation proxy (mocked provider)
- support, the legacy import, error formats and prod-settings guards

## Environment variables

`.env.example` documents all of them. The ones that matter most:

| Variable | Purpose |
|---|---|
| `DJANGO_SECRET_KEY` | **Required.** At least 50 random characters in prod. |
| `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`, `SITE_URL` | Your domain(s). `SITE_URL` builds the password-reset links. |
| `DATABASE_URL`, `REDIS_URL` | Postgres and Redis. Compose sets both. |
| `DJANGO_SECURE_SSL_REDIRECT`, `DJANGO_SECURE_COOKIES`, `DJANGO_HSTS_*` | Transport security. Keep the defaults in prod. |
| `DJANGO_NUM_PROXIES` | Trusted proxies in front of Django (1 for nginx). Used for the client IP in throttles and lockout. |
| `EMAIL_*`, `DEFAULT_FROM_EMAIL`, `SUPPORT_EMAIL_TO` | Password-reset and support emails. |
| `TRANSLATION_PROVIDER`, `MYMEMORY_EMAIL`, `MYMEMORY_KEY` | `mymemory`, `echo` or `none`. The key stays server-side. |
| `THROTTLE_*`, `AXES_*` | Rate limits and lockout policy. |
| `API_DOCS_PUBLIC` | Expose Swagger UI publicly. |

## Deployment checklist

- [ ] `DJANGO_SECRET_KEY` is long and random, stored in a secret manager, and not committed.
- [ ] `DJANGO_DEBUG=false`. `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS` and `SITE_URL` point at the real HTTPS domain.
- [ ] TLS is terminated either by `deploy/nginx/sa7ni-tls.conf.example` (needs nginx ≥ 1.25 for `http2 on`) or by a load balancer that sets `X-Forwarded-Proto`. `DJANGO_SECURE_SSL_REDIRECT=true`.
- [ ] HSTS preload is on by default. Only submit the domain to hstspreload.org once every subdomain serves HTTPS.
- [ ] Strong `POSTGRES_PASSWORD`. The DB isn't exposed (compose publishes only nginx).
- [ ] `REDIS_URL` is set (required for shared throttles and lockout across gunicorn workers).
- [ ] SMTP is configured and `SUPPORT_EMAIL_TO` is set. Test with a password reset.
- [ ] `python manage.py check --deploy` is clean, and `pytest` passes.
- [ ] Create the first admin (`createsuperuser`) and change `DJANGO_ADMIN_URL` if you like (update the nginx `/admin/` location to match).
- [ ] Back up the `pgdata` and `media` volumes.
- [ ] `DJANGO_NUM_PROXIES` matches the real proxy chain (nginx = 1; LB + nginx = 2).
- [ ] Optional: set `MYMEMORY_EMAIL` or `MYMEMORY_KEY` for a higher translation quota.
