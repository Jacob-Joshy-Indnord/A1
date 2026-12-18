# A1 · Shuttle trip lifecycle

This FastAPI service records start and end actions from the driver-app backend and exposes the resulting state for a scheduled departure. The minimal departure table stores only a UUID and lifecycle timestamps. It does not implement the route or schedule feature.

## Run locally

Use Python 3.11+ and a PostgreSQL database. Apply the schema once, using a role with migration privileges:

```sh
python -m pip install -r requirements.txt
export DATABASE_URL='postgresql://localhost/shuttle'
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 --single-transaction -f sql/001_departure_trip.sql
export DRIVER_INTEGRATION_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
python -m uvicorn shuttle.api:app_from_env --factory
```

The schedule writer is responsible for inserting departure IDs before they can receive trip actions. Until schedule integration lands, provision a departure directly in the database for local testing:

```sql
INSERT INTO departures (id) VALUES ('00000000-0000-4000-8000-000000000001');
```

## API

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/departures/{departure_id}/trip` | Read the current trip state |
| `POST` | `/departures/{departure_id}/trip/start` | Record the first start |
| `POST` | `/departures/{departure_id}/trip/end` | Record the first end |

Both actions have no request body and require `Authorization: Bearer <DRIVER_INTEGRATION_TOKEN>`. Keep this credential in the trusted driver-app backend, not in a distributed mobile binary. Use HTTPS outside local development. The token authenticates the integration, not individual drivers; the calling backend must enforce driver assignment. The read endpoint does not expose the driver credential, location, or personal data; deploy behind the rider API gateway if rider authentication is required.

All three endpoints return the `departure_id`, `state` (`not_started`, `started`, or `ended`), and nullable `started_at` and `ended_at` timestamps. Timestamps are recorded by the database. Retried actions return the current state without changing timestamps, and a late start retry does not reopen an ended trip. Ending before a start returns `409`; unknown departures return `404`; invalid or missing driver credentials return `401` on writes. OpenAPI is served at `/docs`.

## Test

```sh
python -m pip install -r requirements-dev.txt
TEST_DATABASE_URL='postgresql://localhost/shuttle_test' python -m pytest -q
```

Use a test database whose user can create schemas. Each integration test creates and removes its own temporary schema and exercises both the HTTP API and PostgreSQL.