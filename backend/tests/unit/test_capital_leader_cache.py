from fastapi import BackgroundTasks

from backend.app.services import capital_leader_cache as cache


def test_saved_leaders_are_served_while_one_refresh_is_scheduled(tmp_path, monkeypatch):
    now = 1000
    calls = []

    def calculate(period, scope, competition, refresh):
        calls.append((period, scope, competition, refresh))
        return {"top": [{"id": f"leader-{len(calls)}"}]}

    monkeypatch.setattr(cache, "CACHE_DIRECTORY", tmp_path)
    monkeypatch.setattr(cache, "time", lambda: now)
    monkeypatch.setattr(cache, "_calculate", calculate)
    params = {"period": "weekend", "scope": "all"}
    assert cache.leaders(BackgroundTasks(), **params)["top"][0]["id"] == "leader-1"
    assert cache.leaders(BackgroundTasks(), **params)["refreshing"] is False
    now += cache.FRESH_SECONDS
    background = BackgroundTasks()
    stale = cache.leaders(background, **params)
    assert stale["refreshing"] is True and stale["top"][0]["id"] == "leader-1"
    duplicate = BackgroundTasks()
    cache.leaders(duplicate, **params)
    assert len(background.tasks) == 1 and not duplicate.tasks
    task = background.tasks[0]
    task.func(*task.args, **task.kwargs)
    assert cache.leaders(BackgroundTasks(), **params)["top"][0]["id"] == "leader-2"
    assert len(calls) == 2
