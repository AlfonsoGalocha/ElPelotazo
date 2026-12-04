"""Bounded read model for bot details and the Arena comparador."""

from datetime import timedelta
from hashlib import sha256

from sqlalchemy import Integer, case, cast, func, literal, or_

from backend.app.db.models.bot_center import BotArenaSnapshot, BotCenterDecision as D, BotSettlement as S

CHART_POINTS = 200


def details(db, initial, *, period_starts=None, cutoffs=None):
    if not initial:
        return {}
    period_starts, cutoffs = period_starts or {}, cutoffs or {}

    def scope(bot_column, clock, *, lower=True):
        conditions = []
        for bot_id in initial:
            condition = bot_column == bot_id
            if lower and bot_id in period_starts:
                condition = condition & (clock >= period_starts[bot_id])
            if bot_id in cutoffs:
                condition = condition & (clock <= cutoffs[bot_id])
            conditions.append(condition)
        return or_(*conditions)

    operations = db.query(D.bot_id, D.id, D.decision_at, D.stake_cents, D.decision,
                          S.status, S.settled_at, S.profit_cents).outerjoin(S, S.decision_id == D.id).filter(
        D.bot_id.in_(initial),
    ).subquery()
    data = {bot_id: dict(curve=[], wins=0, losses=0, volume=0, abstentions=0, pending=0,
                         peak_exposure=0, max_stake=0, drawdown_pct=None, drawdown_cents=None, rank=None) for bot_id in initial}
    for bot_id, skipped, pending, max_stake in db.query(
        operations.c.bot_id, func.sum(case((operations.c.decision == "abstained", 1), else_=0)),
        func.sum(case(((operations.c.decision == "selected") & operations.c.status.is_(None), 1), else_=0)),
        func.max(operations.c.stake_cents),
    ).filter(scope(operations.c.bot_id, operations.c.decision_at)).group_by(operations.c.bot_id):
        data[bot_id].update(abstentions=skipped, pending=pending, max_stake=max_stake)
    exposure = db.query(
        operations.c.bot_id.label("bot_id"), operations.c.id.label("id"), operations.c.decision_at.label("at"),
        operations.c.stake_cents.label("delta"), literal(0).label("kind"),
    ).filter(operations.c.stake_cents > 0, scope(operations.c.bot_id, operations.c.decision_at, lower=False)).union_all(
        db.query(operations.c.bot_id, operations.c.id, operations.c.settled_at.label("at"),
                 (-operations.c.stake_cents).label("delta"), literal(1).label("kind"))
        .filter(operations.c.stake_cents > 0, operations.c.settled_at.is_not(None),
                scope(operations.c.bot_id, operations.c.settled_at, lower=False)),
    ).subquery()
    opens = db.query(exposure.c.bot_id, exposure.c.at, func.sum(exposure.c.delta).over(
        partition_by=exposure.c.bot_id, order_by=(exposure.c.at, exposure.c.kind, exposure.c.id),
        rows=(None, 0),
    ).label("committed")).subquery()
    # Include capital already open at the left boundary in period exposure.
    opening_peak = {}
    if period_starts:
        for bot_id, delta in db.query(exposure.c.bot_id, func.sum(exposure.c.delta)).filter(
            or_(*((exposure.c.bot_id == bot_id) & (exposure.c.at < start) for bot_id, start in period_starts.items())),
        ).group_by(exposure.c.bot_id):
            opening_peak[bot_id] = delta
    for bot_id, peak in db.query(opens.c.bot_id, func.max(opens.c.committed)).filter(
        scope(opens.c.bot_id, opens.c.at),
    ).group_by(opens.c.bot_id):
        data[bot_id]["peak_exposure"] = peak
    for bot_id, peak in opening_peak.items():
        data[bot_id]["peak_exposure"] = max(data[bot_id]["peak_exposure"], peak)

    order = (S.settled_at, D.match_id, D.id)
    window = {"partition_by": D.bot_id, "order_by": order, "rows": (None, 0)}
    settled = db.query(
        D.bot_id, S.settled_at.label("at"),
        func.sum(S.profit_cents).over(**window).label("profit"),
        func.sum(D.stake_cents).over(**window).label("volume"),
        func.sum(case((S.status == "won", 1), else_=0)).over(**window).label("wins"),
        func.row_number().over(**window).label("n"),
        func.count().over(partition_by=D.bot_id).label("total"),
    ).join(S, S.decision_id == D.id).filter(S.status.in_(("won","lost")), scope(D.bot_id, S.settled_at)).subquery()
    # SQL computes the cumulative curve and emits up to CHART_POINTS per bot.
    stride = cast(func.ceil(settled.c.total / float(CHART_POINTS)), Integer)
    points = db.query(settled).filter(
        (settled.c.n == 1) | (settled.c.n == settled.c.total) | ((settled.c.n % stride) == 0),
    ).order_by(settled.c.bot_id, settled.c.n)
    for row in points:
        r = data[row.bot_id]
        if not r["curve"]:
            r["curve"].append(dict(at=(row.at - timedelta(microseconds=1)).isoformat(timespec="microseconds") + "Z",
                                   equity=initial[row.bot_id], reliability=None))
        point = dict(at=row.at.isoformat(timespec="microseconds") + "Z",
                     equity=initial[row.bot_id] + row.profit, reliability=row.wins / row.n)
        if r["curve"][-1]["at"] == point["at"]:
            r["curve"][-1] = point
        else:
            r["curve"].append(point)
        r.update(volume=row.volume, wins=row.wins, losses=row.n-row.wins)
    # Calculate drawdown on the full SQL window, before graph thinning.
    opening = case(initial, value=settled.c.bot_id, else_=0)
    equity = settled.c.profit + opening
    peak = func.max(settled.c.profit).over(partition_by=settled.c.bot_id, order_by=settled.c.n, rows=(None, 0))
    drawdowns = db.query(
        settled.c.bot_id, equity.label("equity"), (opening + case((peak > 0, peak), else_=0)).label("peak"),
    ).subquery()
    for bot_id, drawdown, drawdown_cents in db.query(
        drawdowns.c.bot_id, func.max((drawdowns.c.peak - drawdowns.c.equity) / func.nullif(drawdowns.c.peak, 0)),
        func.max(drawdowns.c.peak - drawdowns.c.equity),
    ).group_by(drawdowns.c.bot_id):
        data[bot_id].update(drawdown_pct=float(drawdown) if drawdown is not None else None,
                            drawdown_cents=drawdown_cents)
    if cutoffs:
        # Match the selections actually settled in each compared period instead
        # of relying on the Arena's lifetime fingerprint of all commitments.
        digests = {bot_id: sha256() for bot_id in initial}
        selections = db.query(D.bot_id, D.match_id, D.market, S.status).join(
            S, S.decision_id == D.id,
        ).filter(S.status.in_(("won", "lost")), scope(D.bot_id, S.settled_at)).order_by(
            D.bot_id, D.match_id, D.market, S.status,
        )
        for bot_id, match, market, status in selections.yield_per(500):
            digests[bot_id].update(f"{match}:{market}:{status}\n".encode())
        for bot_id, digest in digests.items():
            data[bot_id]["settled_fingerprint"] = digest.hexdigest() if data[bot_id]["wins"]+data[bot_id]["losses"] else None
    return data


def arena_position(db, snapshot):
    if snapshot is None or not snapshot.settled_count:
        return None
    other = BotArenaSnapshot
    return 1 + db.query(other.id).filter(
        other.period == snapshot.period, other.period_start == snapshot.period_start, other.settled_count > 0,
        (other.net_profit_cents > snapshot.net_profit_cents) |
        ((other.net_profit_cents == snapshot.net_profit_cents) & (other.bot_id < snapshot.bot_id)),
    ).count()
