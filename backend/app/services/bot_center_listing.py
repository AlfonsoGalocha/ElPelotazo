"""Shared SQL search and pagination for persisted bot lists."""

import json

from sqlalchemy import String, cast, func, literal, or_
from sqlalchemy.dialects.postgresql import JSONB

from backend.app.db.models.bot_center import Bot, BotConfig, SupervisorReport


def search_bots(query, term):
    if not term or not term.strip():
        return query
    term = term.strip()
    fields = [BotConfig.name.icontains(term, autoescape=True),
              BotConfig.strategy.icontains(term, autoescape=True)]
    if term.lstrip("#").isdigit():
        fields.append(Bot.id == int(term.lstrip("#")))
    return query.filter(or_(*fields))


def paginate(query, page, size):
    total = query.order_by(None).count()
    page = min(page, max(1, (total + size - 1) // size))
    return {"total": total, "page": page, "page_size": size,
            "rows": query.offset((page - 1) * size).limit(size).all()}


def latest_report_ids(db, scopes=None):
    query = db.query(
        SupervisorReport.id, SupervisorReport.scope,
        func.row_number().over(
            partition_by=SupervisorReport.scope,
            order_by=(SupervisorReport.run_at.desc(), SupervisorReport.id.desc()),
        ).label("position"),
    ).filter(SupervisorReport.report_type == "state_classification",
             SupervisorReport.scope.like("bot:%"))
    return (query.filter(SupervisorReport.scope.in_(scopes)) if scopes is not None else query).subquery()


def with_latest_report(query, db, *, required, bot_ids=None):
    latest = latest_report_ids(db, [f"bot:{bot_id}" for bot_id in bot_ids] if bot_ids is not None else None)
    return query.join(
        latest, (latest.c.scope == literal("bot:") + cast(Bot.id, String)) & (latest.c.position == 1),
        isouter=not required,
    ).join(SupervisorReport, SupervisorReport.id == latest.c.id, isouter=not required)


def filter_capital_method(query, method):
    if not method:
        return query
    if method.startswith("config:"):
        from backend.app.services.bot_center_constructor import catalog_capital_configs

        name = method.removeprefix("config:")
        preset = next((entry for entry in catalog_capital_configs(query.session) if entry["name"] == name), None)
        if preset is None:
            return query.filter(False)
        params = json.dumps(preset["params"], ensure_ascii=False)
        if query.session.get_bind().dialect.name == "postgresql":
            return query.filter(BotConfig.capital_method == preset["method"],
                                cast(BotConfig.capital_method_params, JSONB) == cast(literal(params, type_=String), JSONB))
        return query.filter(BotConfig.capital_method == preset["method"],
                            func.json(BotConfig.capital_method_params) == func.json(params))
    return query.filter(BotConfig.capital_method == method)
