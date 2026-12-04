ALTER TABLE bot_center_decisions ALTER COLUMN strategy_capture_match_id DROP NOT NULL;
ALTER TABLE bot_center_decisions ADD COLUMN IF NOT EXISTS prematch_observed_at timestamp;
ALTER TABLE bot_center_decisions ADD COLUMN IF NOT EXISTS prematch_version varchar(40);

ALTER TABLE bot_center_decisions ADD CONSTRAINT ck_bot_decision_temporal_source
    CHECK (
        (strategy_capture_match_id IS NOT NULL AND prematch_observed_at IS NULL AND prematch_version IS NULL)
        OR
        (strategy_capture_match_id IS NULL AND prematch_observed_at IS NOT NULL AND prematch_version IS NOT NULL)
    ) NOT VALID;
ALTER TABLE bot_center_decisions ADD CONSTRAINT fk_bot_decision_prematch
    FOREIGN KEY (match_id, kickoff_utc, prematch_version, prematch_observed_at)
    REFERENCES prematch_events(match_id, scheduled_kickoff, version, observed_at) NOT VALID;
ALTER TABLE bot_center_decisions VALIDATE CONSTRAINT ck_bot_decision_temporal_source;
ALTER TABLE bot_center_decisions VALIDATE CONSTRAINT fk_bot_decision_prematch;
