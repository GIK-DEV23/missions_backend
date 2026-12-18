# Performance review (December 2026)

Scope: database queries per request, caching with Redis, and the backend Docker
image. Measured, not guessed: query counts come from
`api/missions/test_query_counts.py`, image sizes from `docker history`.

Production today: one Oracle VM (1/8 OCPU, 1 GB RAM), database 11 MB, the
largest app table has a few dozen rows. Nothing is slow **yet** at this size;
the work below is so it stays fast as souls and missions grow into thousands.

## 1. N+1 queries (fixed, branch `perf/query-optimizations`)

An N+1 is a list endpoint that runs extra queries **for every row**, so a page
of 200 rows runs hundreds of queries. The test seeds 2 rows, then 8, calls every
read endpoint as an admin, and fails if a query count grows with the rows.

| Endpoint | Before (2 → 8 rows) | After | Per page at the app's page size, before |
|---|---|---|---|
| `GET /api/souls/` | 12 → 36 | 4 → 4 | ~800 queries (page_size=200) |
| `GET /api/missions/` | 8 → 20 | 4 → 4 | ~200 queries (page_size=100) |
| `GET /api/missions/my-registrations/` | 4 → 10 | 2 → 2 | 1 per registration |
| `GET /api/souls/progress_updates/` | 8 → 20 | 4 → 4 | 2 per update |
| `GET /api/notifications/` | 6 → 12 | 4 → 4 | 1 per notification |
| `GET /api/personal-missions/` | 6 → 12 | 4 → 4 | 1 per mission |
| `GET /api/audit_logs/` | 6 → 12 | 4 → 4 | 1 per entry |
| `GET /api/users/` | 7 → 13 | 5 → 5 | 1 per user (roles) |

How: `select_related` for the related rows each `to_dict` reads,
`prefetch_related("roles")` for users, and `self.x_id` in place of
`self.x.id` (reading the id does not need the related row).

All other read endpoints were already constant.

### Bug found on the way: inflated mission counts

`mission_details` counted souls and participants with two `Count()`s in one
query. Both joins multiply each other's rows: a mission with 2 souls and 3
participants showed **6 souls won**. Both the detail and the list now use one
subquery per count (`_mission_counts` in `missions/selectors.py`), covered by
`MissionCountsAreExactTests`. Production mission pages will show the correct
(lower) numbers after this deploys.

### Still per row (left for later)

- `GET /api/moderation/reports/`: each report loads the reported content
  for its preview (a testimony, miracle, soul or user). Fix: group the page's
  reports by `content_type` and load each type with one `filter(pk__in=...)`.
  Admin-only, 20 per page, so low impact. Listed in the test as a known
  exception (`KNOWN_PER_ROW`).

## 2. Per-request cost of being logged in

Every authenticated request runs 2 queries before the endpoint itself: load the
user from the token, then `roles.filter(permissions__contains=...)` for
`@require_permission`. Constant, cheap now (~1 ms each), but it is on every
request.

## 3. Redis caching: proposals (not implemented)

Redis is already configured as Django's cache (`CACHES` in settings). Caching
trades freshness for speed, so each item says what goes stale and for how long.

| What | Key | TTL | Invalidate when | Why |
|---|---|---|---|---|
| Analytics overview | `analytics:overview:{year}` | 10 min | TTL only (a dashboard) | 31 queries per call, grows with months and age groups |
| Per-mission analytics | `analytics:mission:{id}` | 5 min | soul added/edited on that mission | ~10 queries, heavy aggregates |
| User's permissions | `perms:{user_id}` | 5 min | role assigned/removed, role permissions edited | removes 1 query from **every** request |
| Locations, categories | `locations:v{n}`, `categories:v{n}` | 1 h | any save/delete (bump version) | rarely change, read on every mission form |
| Featured testimonies | `testimonies:featured:{limit}` | 2 min | testimony approved/featured | mobile home screen calls it constantly (69 times in a day from one phone) |
| Public mission page | `mission:public:{id}` | 2 min | mission saved | public, shareable link |

Not cached: anything per user that changes often (souls lists, notifications,
registrations); stale data there is a bug, and the N+1 fixes already make
them cheap.

Suggested shape: a small helper in `base/utils/cache.py`
(`cached(key, ttl, fn)`), with invalidation in the services that write (they
already log audit events, so the hook points exist).

## 4. Indexes (when data grows)

Not needed at today's size (Postgres reads these tables from memory). Add when
souls pass ~10k rows, checking `EXPLAIN ANALYZE` first:

- `souls (user_id, deleted_at)` and `souls (mission_id, status)`: list
  visibility and mission counts.
- `souls (date_added)`: analytics by year and month.
- `missions (is_archived, start_date)`: the missions list.
- `notifications (user_id, created_at)`: the notifications list order.
- Text search (`icontains` on names) cannot use a normal index; a `pg_trgm`
  index if search gets slow.

On a large table, add them with `AddIndexConcurrently` in a migration with
`atomic = False`.

## 5. Server resources

- **CPU**: the VM gets 1/8 of a core; at times the host takes up to half of
  that back ("steal"), which can make single requests stall. Not fixable in
  code; the reason to keep per-request work small.
- **Memory**: ~430 MB of swap in use. The backend uses ~170 MB. See the Docker
  image section for the runtime change (gunicorn) and its memory budget.

## 6. Docker image (branch `perf/docker-image`)

| | Before | After |
|---|---|---|
| Image size | 1.68 GB | 474 MB (28%) |
| Backend memory | 167 MB (runserver) | 135 MB (gunicorn, 2 workers) |
| First request after a deploy | ~12 s | 20 ms |
| Process user | root | `app` (unprivileged) |

The change:

- Multi-stage build: compilers and Poetry stay in the build stage; the final
  image has Python, the installed packages and the code.
- `black`, `isort`, `mypy` (formatters/type checker, ~60 MB) moved to the dev
  dependency group: CI still installs them, production does not.
- Runs as a non-root user; gunicorn in place of `runserver` (the dev server).
- `DEBUG` defaults to off when the variable is missing.
- Bytecode compiled at build time and URL routes loaded before the workers
  fork (`--preload`), which is what removed the slow first request.
- The access log records each request's duration in ms, so slow requests
  can be found in the logs.

Further option: pandas + numpy are ~100 MB and used only to read the
CSV/Excel bulk soul upload (`base/utils/file_parser.py`). Python's `csv`
module plus `openpyxl` would do the same in a few MB, at the cost of
rewriting the parser.

## Rollout

1. Merge `perf/query-optimizations` (code only, no migrations). Deploys
   through CI as usual.
2. Merge `perf/docker-image` separately, at a quiet time, and watch the first
   deploy: it changes how the backend process starts.
3. Caching: pick items from section 3, one PR each, starting with analytics.
