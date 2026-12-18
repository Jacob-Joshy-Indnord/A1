from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

import psycopg
from psycopg.rows import class_row

TripState = Literal["not_started", "started", "ended"]
TripAction = Literal["start", "end"]


class DepartureNotFound(Exception):
    pass


class TripNotStarted(Exception):
    pass


@dataclass(frozen=True)
class DepartureTrip:
    departure_id: UUID
    started_at: datetime | None
    ended_at: datetime | None

    @property
    def state(self) -> TripState:
        if self.ended_at is not None:
            return "ended"
        if self.started_at is not None:
            return "started"
        return "not_started"


class TripRepository:
    def __init__(self, database_url: str):
        self.database_url = database_url

    def get_trip(self, departure_id: UUID) -> DepartureTrip:
        with psycopg.connect(self.database_url, row_factory=class_row(DepartureTrip)) as conn:
            trip = conn.execute(
                "SELECT id AS departure_id, started_at, ended_at FROM departures WHERE id = %s",
                (departure_id,),
            ).fetchone()
            if trip is None:
                raise DepartureNotFound
            return trip

    def record_action(self, departure_id: UUID, action: TripAction) -> DepartureTrip:
        with psycopg.connect(self.database_url, row_factory=class_row(DepartureTrip)) as conn:
            # Serialize actions for this departure, including retries from other app workers.
            trip = conn.execute(
                """SELECT id AS departure_id, started_at, ended_at
                   FROM departures WHERE id = %s FOR UPDATE""",
                (departure_id,),
            ).fetchone()
            if trip is None:
                raise DepartureNotFound

            if action == "start":
                if trip.started_at is not None:
                    return trip
                update = """UPDATE departures SET started_at = clock_timestamp() WHERE id = %s
                            RETURNING id AS departure_id, started_at, ended_at"""
            else:
                if trip.ended_at is not None:
                    return trip
                if trip.started_at is None:
                    raise TripNotStarted
                update = """UPDATE departures
                            SET ended_at = GREATEST(clock_timestamp(), started_at) WHERE id = %s
                            RETURNING id AS departure_id, started_at, ended_at"""

            updated_trip = conn.execute(update, (departure_id,)).fetchone()
            assert updated_trip is not None  # The matching row is locked until commit.
            return updated_trip
