CREATE TABLE IF NOT EXISTS bot_research_protocols (
    id varchar(64) PRIMARY KEY,
    starts_at timestamp without time zone NOT NULL,
    spec json NOT NULL
);
CREATE TABLE IF NOT EXISTS bot_research_looks (
    protocol_id varchar(64) NOT NULL REFERENCES bot_research_protocols(id),
    family varchar(24) NOT NULL,
    checkpoint integer NOT NULL,
    evaluated_at timestamp without time zone NOT NULL,
    payload json NOT NULL,
    PRIMARY KEY (protocol_id, family, checkpoint)
);
DO $$
DECLARE relation_name text;
BEGIN
    FOREACH relation_name IN ARRAY ARRAY['bot_research_protocols','bot_research_looks'] LOOP
        EXECUTE format('CREATE TRIGGER research_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON %I
                         FOR EACH STATEMENT EXECUTE FUNCTION prevent_historical_rewrite()', relation_name);
    END LOOP;
END $$;
