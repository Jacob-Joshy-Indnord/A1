import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo

from shuttle.api import create_app

SCHEMA = Path(__file__).resolve().parents[1] / "sql" / "001_departure_trip.sql"
DRIVER_HEADERS = {"Authorization": "Bearer test-driver-integration"}


@pytest.fixture
def database_url():
    base_url = os.getenv("TEST_DATABASE_URL")
    if not base_url:
        pytest.fail("Set TEST_DATABASE_URL to a PostgreSQL database (see README).")
    schema_name = f"test_{uuid4().hex}"
    with psycopg.connect(base_url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema_name)))
        try:
            url = make_conninfo(base_url, options=f"-c search_path={schema_name}")
            with psycopg.connect(url) as connection:
                connection.execute(SCHEMA.read_text())
            yield url
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema_name)))


@pytest.fixture
def departure_trip(database_url):
    departure_id = uuid4()
    with psycopg.connect(database_url) as connection:
        connection.execute("INSERT INTO departures (id) VALUES (%s)", (departure_id,))
    return f"/departures/{departure_id}/trip"


@pytest.fixture
def client(database_url):
    with TestClient(create_app(database_url, "test-driver-integration")) as test_client:
        yield test_client


def test_driver_starts_and_ends_departure(client, departure_trip, database_url):
    initial = client.get(departure_trip)
    assert initial.status_code == 200
    assert initial.json() == {
        "departure_id": departure_trip.split("/")[2],
        "state": "not_started",
        "started_at": None,
        "ended_at": None,
    }

    start = client.post(f"{departure_trip}/start", headers=DRIVER_HEADERS)
    assert start.status_code == 200
    started = client.get(departure_trip).json()
    assert started == start.json()
    assert started["state"] == "started"
    started_at = datetime.fromisoformat(started["started_at"])
    assert started_at.utcoffset() is not None
    assert started["ended_at"] is None

    end = client.post(f"{departure_trip}/end", headers=DRIVER_HEADERS)
    assert end.status_code == 200
    ended = end.json()
    assert ended["state"] == "ended"
    assert ended["started_at"] == started["started_at"]
    assert datetime.fromisoformat(ended["ended_at"]) >= started_at

    with TestClient(create_app(database_url, "test-driver-integration")) as fresh_client:
        assert fresh_client.get(departure_trip).json() == ended


def test_end_before_start_does_not_change_departure(client, departure_trip):
    end = client.post(f"{departure_trip}/end", headers=DRIVER_HEADERS)
    assert end.status_code == 409
    assert client.get(departure_trip).json()["state"] == "not_started"


def test_retries_do_not_overwrite_timestamps_or_reopen_trip(client, departure_trip):
    def action(name):
        response = client.post(f"{departure_trip}/{name}", headers=DRIVER_HEADERS)
        assert response.status_code == 200
        return response.json()

    assert action("start") == action("start")
    ended = action("end")
    assert action("end") == ended
    assert action("start") == ended
    assert client.get(departure_trip).json() == ended


def test_concurrent_start_retries_record_one_timestamp(client, departure_trip):
    def start(_):
        response = client.post(f"{departure_trip}/start", headers=DRIVER_HEADERS)
        assert response.status_code == 200
        return response.json()

    with ThreadPoolExecutor(max_workers=4) as workers:
        results = list(workers.map(start, range(8)))
    assert all(result == results[0] for result in results)
    assert results[0]["state"] == "started"


def test_unknown_departure_is_not_created(client):
    url = f"/departures/{uuid4()}/trip"
    assert client.get(url).status_code == 404
    for action in ("start", "end"):
        assert client.post(f"{url}/{action}", headers=DRIVER_HEADERS).status_code == 404
    assert client.get(url).status_code == 404


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer invalid"}])
def test_only_driver_integration_can_write(client, departure_trip, headers):
    for action in ("start", "end"):
        assert client.post(f"{departure_trip}/{action}", headers=headers).status_code == 401
    assert client.get(departure_trip).json()["state"] == "not_started"
