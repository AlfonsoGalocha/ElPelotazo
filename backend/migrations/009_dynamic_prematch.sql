CREATE TABLE IF NOT EXISTS prematch_events (
    match_id integer NOT NULL REFERENCES matches(id),
    scheduled_kickoff timestamp NOT NULL,
    version varchar(40) NOT NULL,
    observed_at timestamp NOT NULL,
    kind varchar(16) NOT NULL CHECK (kind IN ('evaluation', 'close', 'cancelled')),
    payload json NOT NULL,
    PRIMARY KEY (match_id, scheduled_kickoff, version, observed_at)
);
CREATE UNIQUE INDEX IF NOT EXISTS ix_prematch_terminal
    ON prematch_events (match_id, scheduled_kickoff, version)
    WHERE kind IN ('close', 'cancelled');
CREATE INDEX IF NOT EXISTS ix_prematch_period
    ON prematch_events (version, scheduled_kickoff) WHERE kind = 'close';

DROP TRIGGER IF EXISTS prematch_append_only ON prematch_events;
CREATE TRIGGER prematch_append_only BEFORE UPDATE OR DELETE ON prematch_events
    FOR EACH ROW EXECUTE FUNCTION prevent_historical_rewrite();
