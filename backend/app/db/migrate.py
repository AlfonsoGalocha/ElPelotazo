"""Transactional PostgreSQL migrations for the Bot Center.

The ORM bootstrap provides the base application schema. Bot migrations are
serialized across the API, scheduler and explicit CLI runs.
"""

from hashlib import sha256
from pathlib import Path
import re

from sqlalchemy import text

SCRIPT_DIR = Path(__file__).resolve().parents[2] / "migrations"
FIRST_BOT_MIGRATION = 4

APPEND_ONLY = """
DO $migration$
BEGIN
    IF to_regprocedure('prevent_historical_rewrite()') IS NULL THEN
        CREATE FUNCTION prevent_historical_rewrite() RETURNS trigger LANGUAGE plpgsql AS $function$
        BEGIN
            RAISE EXCEPTION 'Historical table % is append-only (% rejected)', TG_TABLE_NAME, TG_OP
                USING ERRCODE = 'integrity_constraint_violation';
        END
        $function$;
    END IF;
END
$migration$;
"""


def migrate_bot_center(engine):
    if engine.dialect.name != "postgresql":
        return []
    migrations = [(int(path.name.split("_", 1)[0]), path) for path in sorted(SCRIPT_DIR.glob("[0-9][0-9][0-9]_*.sql"))]
    applied = []
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(391780243)"))
        conn.execute(text("SET LOCAL lock_timeout = '10s'"))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS bot_center_schema_migrations (
                version integer PRIMARY KEY, name text NOT NULL, checksum text NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
        """))
        recorded = dict(conn.execute(text("SELECT version, checksum FROM bot_center_schema_migrations")).all())
        for version, path in migrations:
            if version < FIRST_BOT_MIGRATION:
                continue
            body = path.read_text(encoding="utf-8")
            digest = sha256(body.encode()).hexdigest()
            if version in recorded:
                if recorded[version] != digest:
                    raise RuntimeError(f"La migración aplicada {path.name} cambió de contenido")
                continue
            if version == FIRST_BOT_MIGRATION:
                conn.exec_driver_sql(APPEND_ONLY, execution_options={"no_parameters": True})
            # The runner owns the transaction, including the checksum record.
            conn.exec_driver_sql(re.sub(r"(?m)^(?:BEGIN|COMMIT);\s*$", "", body), execution_options={"no_parameters": True})
            conn.execute(text("""
                INSERT INTO bot_center_schema_migrations(version, name, checksum)
                VALUES (:version, :name, :checksum)
            """), dict(version=version, name=path.name, checksum=digest))
            applied.append(path.name)
    return applied
