-- The schedule service will provision these departures; lifecycle actions never create them.
CREATE TABLE departures (
    id uuid PRIMARY KEY,
    started_at timestamptz,
    ended_at timestamptz,
    CONSTRAINT departure_trip_end_after_start CHECK (
        ended_at IS NULL OR (started_at IS NOT NULL AND ended_at >= started_at)
    )
);
