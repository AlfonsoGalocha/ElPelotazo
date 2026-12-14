"""Small persistent snapshots for the three Strategy Lab leader cards."""

import json
import logging
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from time import time

from backend.app.db.database import SessionLocal
from backend.app.services.capital_ranking import ranking

CACHE_DIRECTORY = Path("data") / "cache" / "strategy-leaders"
FRESH_SECONDS = 300
logger = logging.getLogger(__name__)
_refresh_lock = Lock()
_refreshing: set[Path] = set()


def _calculate(period, scope, competition, refresh):
    with SessionLocal() as db:
        return ranking(db, period=period, scope=scope, competition=competition, market_scope="combined",
                       compact=True, category="profit", min_settled=10, size=3, refresh=refresh)


def _read(path):
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload["stored_at"], payload["result"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _write(path, result):
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            json.dump({"stored_at": time(), "result": result}, handle)
        temporary.replace(path)
    except OSError:
        logger.warning("Unable to persist Strategy Lab leader snapshot", exc_info=True)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _refresh(path, period, scope, refresh):
    try:
        _write(path, _calculate(period, scope, None, refresh))
    except Exception:
        logger.exception("Unable to refresh Strategy Lab leader snapshot")
    finally:
        with _refresh_lock:
            _refreshing.discard(path)


def leaders(background, *, period, scope, competition=None, refresh=0):
    # Bound persistent storage to nine snapshots. Competition-specific views
    # still use the ranking engine's shared in-memory cache.
    if competition:
        return _calculate(period, scope, competition, refresh)
    path = CACHE_DIRECTORY / f"v1-{scope}-{period}.json"
    saved = _read(path)
    if saved is None:
        result = _calculate(period, scope, None, refresh)
        _write(path, result)
        return result

    stored_at, result = saved
    # Browser refresh tokens are Unix milliseconds. A subsequent poll with
    # the same token can reuse a snapshot created after it was requested.
    stale = time() - stored_at >= FRESH_SECONDS or refresh > stored_at * 1000
    if stale:
        with _refresh_lock:
            if path not in _refreshing:
                _refreshing.add(path)
                background.add_task(_refresh, path, period, scope, refresh)
    return {**result, "refreshing": stale}
