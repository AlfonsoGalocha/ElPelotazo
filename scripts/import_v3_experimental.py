"""Reuse verified fixture responses, then fill missing statistics in bounded batches."""

import argparse
import json
from pathlib import Path

from backend.app.db.database import session_scope
from backend.app.db.models.matches import Match, MatchStatistics
from backend.app.ingestion.api_football.fixtures_provider import ApiFootballMatchProvider
from backend.app.normalization.competitions import EXPERIMENTAL_CATALOG, V3_EXPERIMENTAL_COMPETITIONS
from backend.app.services.champions_statistics import regulation_statistics
from backend.app.services.experimental_leagues import import_league


class AuditedFixtures(ApiFootballMatchProvider):
    def __init__(self, cache: Path):
        super().__init__()
        self.cache = cache

    def _get(self, path, params):
        if path == "/fixtures" and params.keys() == {"league", "season"}:
            snapshot = self.cache / f"fixtures_league-{params['league']}_season-{params['season']}.json"
            if snapshot.exists():
                cached = json.loads(snapshot.read_text())
                rows = cached["rows"]
                if rows and all(row["league"]["id"] == params["league"] for row in rows):
                    self.last_raw_responses.append({
                        "path": path, "params": params,
                        "response": {"response": rows, "audit_observed_at": cached["observed_at"]},
                    })
                    return rows
        return super()._get(path, params)


def reuse_stat_samples(db, provider, code):
    league_id = EXPERIMENTAL_CATALOG[code][2]
    for snapshot in sorted(provider.cache.glob("fixtures_ids-*.json")):
        cached = json.loads(snapshot.read_text())
        rows = cached["rows"]
        if not rows or any(row["league"]["id"] != league_id for row in rows):
            continue
        values_by_id = {f"api-football-{row['fixture']['id']}": regulation_statistics(row) for row in rows}
        fixtures = db.query(Match).filter(Match.provider == provider.name, Match.provider_id.in_(values_by_id)).all()
        for fixture in fixtures:
            values = values_by_id[fixture.provider_id]
            if not values:
                continue
            if fixture.statistics is None:
                fixture.statistics = MatchStatistics(match_id=fixture.id)
            for key, value in values.items():
                if getattr(fixture.statistics, key) is None:
                    setattr(fixture.statistics, key, value)
    db.commit()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("competitions", nargs="+", choices=V3_EXPERIMENTAL_COMPETITIONS)
    parser.add_argument("--batches", type=int, default=0, choices=range(111), metavar="0..110")
    args = parser.parse_args()
    for code in args.competitions:
        provider = AuditedFixtures(args.cache)
        with session_scope() as db:
            result = import_league(db, code, provider=provider, batches=0)
            if result["status"] != "imported":
                print(json.dumps(result), flush=True)
                continue
            reuse_stat_samples(db, provider, code)
            if args.batches:
                from backend.app.services.champions_statistics import refresh_champions_statistics
                from backend.app.services.experimental_leagues import provider_budget
                if provider_budget(provider, args.batches + 1):
                    result["additional_statistics"] = refresh_champions_statistics(db, provider, args.batches, code)
            print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
