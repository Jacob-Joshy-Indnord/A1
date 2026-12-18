import os
from datetime import datetime
from secrets import compare_digest
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict

from shuttle.trips import DepartureNotFound, DepartureTrip, TripAction, TripNotStarted, TripRepository, TripState


class TripResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    departure_id: UUID
    state: TripState
    started_at: datetime | None
    ended_at: datetime | None


def create_app(database_url: str, driver_token: str) -> FastAPI:
    if not database_url.strip() or not driver_token.strip():
        raise ValueError("Database URL and driver integration token must be non-empty")

    app = FastAPI(title="Shuttle Trip Lifecycle")
    trips = TripRepository(database_url)
    bearer = HTTPBearer(auto_error=False)

    def require_driver(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Security(bearer)],
    ) -> None:
        if credentials is None or not compare_digest(
            credentials.credentials.encode(), driver_token.encode()
        ):
            raise HTTPException(
                status_code=401,
                detail="Valid driver integration credentials required",
                headers={"WWW-Authenticate": "Bearer"},
            )

    def record_action(departure_id: UUID, action: TripAction) -> DepartureTrip:
        try:
            return trips.record_action(departure_id, action)
        except DepartureNotFound:
            raise HTTPException(status_code=404, detail="Departure not found") from None
        except TripNotStarted:
            raise HTTPException(status_code=409, detail="Trip has not started") from None

    not_found = {404: {"description": "Departure not found"}}
    write_errors = {**not_found, 401: {"description": "Invalid driver integration credentials"}}

    @app.get("/departures/{departure_id}/trip", response_model=TripResponse, responses=not_found)
    def get_trip(departure_id: UUID) -> DepartureTrip:
        try:
            return trips.get_trip(departure_id)
        except DepartureNotFound:
            raise HTTPException(status_code=404, detail="Departure not found") from None

    @app.post(
        "/departures/{departure_id}/trip/start",
        response_model=TripResponse,
        responses=write_errors,
        dependencies=[Depends(require_driver)],
    )
    def start_trip(departure_id: UUID) -> DepartureTrip:
        return record_action(departure_id, "start")

    @app.post(
        "/departures/{departure_id}/trip/end",
        response_model=TripResponse,
        responses={**write_errors, 409: {"description": "Trip has not started"}},
        dependencies=[Depends(require_driver)],
    )
    def end_trip(departure_id: UUID) -> DepartureTrip:
        return record_action(departure_id, "end")

    return app


def app_from_env() -> FastAPI:
    return create_app(os.environ["DATABASE_URL"], os.environ["DRIVER_INTEGRATION_TOKEN"])
