"""Frozen candidate research cohorts built from independent Coliseum reports."""
from collections import defaultdict
from hashlib import sha256

from sqlalchemy import func, select

from backend.app.db.models.bot_center import SupervisorReport

MAX_CANDIDATES = 15
ROLES = ("Conservador", "Crítico", "Escéptico", "Auditor", "Estratega", "Matemático", "Superviviente")


def available_reports(db, cutoff):
    """Use one observed, already published revision across all combinations."""
    latest = db.execute(select(SupervisorReport.run_at, SupervisorReport.payload).where(
        SupervisorReport.report_type == "coliseum_v1", SupervisorReport.scope == "coliseum:0",
        SupervisorReport.run_at <= cutoff,
    ).order_by(SupervisorReport.run_at.desc(), SupervisorReport.id.desc()).limit(1)).one_or_none()
    if not latest:
        return None, []
    stamp, meta = latest
    rows = db.execute(select(SupervisorReport.id, SupervisorReport.payload).where(
        SupervisorReport.report_type == "coliseum_v1", SupervisorReport.scope.like("coliseum:0:%"),
        SupervisorReport.run_at == stamp,
    ).order_by(SupervisorReport.id))
    return meta["revision"], [
        {**{k: v for k, v in bot.items() if k != "estimate"},
         "estimate": {k: v for k, v in (bot["estimate"] or {}).items() if k != "path"},
         "report_id": report_id}
        for report_id, payload in rows for bot in payload.get("rows", [])
    ]


def representatives(rows):
    by_strategy = defaultdict(list)
    for row in rows:
        if row["settled"] and not row["fallen_at"]:
            by_strategy[row["strategy"]].append(row)
    result = {}
    for strategy, candidates in sorted(by_strategy.items()):
        selected = {}
        for candidate in sorted(candidates, key=lambda row: (-row["days"], -row["settled"], row["id"])):
            selected.setdefault(candidate["method"], candidate)
        result[strategy] = [
            {"bot_id": item["id"], "method": item["method"], "role": ROLES[index],
             "report_id": item["report_id"], "days": item["days"], "settled": item["settled"]}
            for index, item in enumerate(list(selected.values())[:len(ROLES)])
        ]
    return result


def _votes(candidate, peers, delegations):
    votes = []
    baseline = sorted(peer["max_dd"] for peer in peers)
    typical_drawdown = baseline[len(baseline)//2]
    for strategy, agents in delegations.items():
        if not agents:
            continue
        agent = agents[0]
        if strategy == candidate["strategy"]:
            vote, reason = "abstención", "Conflicto de interés: delegación de la candidatura."
        elif agent["days"] < 20:
            vote, reason = "abstención", "El representante aún tiene poca evidencia liquidada."
        elif candidate["max_dd"] > typical_drawdown:
            vote, reason = "objeción", "El drawdown supera la mediana de su propio grupo."
        else:
            vote, reason = "apoyo", "Resultado positivo y drawdown dentro de la mitad inferior de su grupo."
        votes.append({**agent, "strategy": strategy, "vote": vote, "reason": reason})
    return votes


def independent_verdicts(db, candidates, cutoff):
    scopes = [f"bot:{item['bot_id']}" for item in candidates]
    if not scopes:
        return
    report_ids = select(func.max(SupervisorReport.id)).where(
        SupervisorReport.report_type == "state_classification", SupervisorReport.scope.in_(scopes),
        SupervisorReport.run_at <= cutoff,
    ).group_by(SupervisorReport.scope)
    by_bot = {report.scope: report for report in db.scalars(
        select(SupervisorReport).where(SupervisorReport.id.in_(report_ids))
    )}
    for candidate in candidates:
        report = by_bot.get(f"bot:{candidate['bot_id']}")
        candidate["supervisor_state"] = report.payload.get("state") if report else None
        candidate["supervisor_report_id"] = report.id if report else None
        if not report or candidate["supervisor_state"] not in ("elite", "candidato_elite"):
            candidate["controls"]["senate_with_risk_filter"] = None
        if candidate["supervisor_state"] == "en_deterioro":
            candidate["verdict"] = "Deterioro detectado en el informe independiente"
        elif not report:
            candidate["verdict"] = "Informe independiente no disponible"


def nominate(rows, revision):
    delegations = representatives(rows)
    by_group = defaultdict(list)
    for row in rows:
        if not row["fallen_at"] and row["settled"] >= 100 and row["days"] >= 20:
            by_group[row["strategy"], row["category"], row["universe"]].append(row)
    proposed = defaultdict(list)
    for group, peers in sorted(by_group.items()):
        if len({peer["method"] for peer in peers}) < 2:
            continue
        arena = max(peers, key=lambda row: (row["net"], -row["id"]))
        valid = [peer for peer in peers if peer["estimate"].get("sample", 0) >= 100
                 and peer["estimate"].get("days", 0) >= 20]
        supervisor = max(valid, key=lambda row: (row["estimate"]["growth"], -row["id"]), default=None)
        independent = [peer for peer in peers if not peer["progression"] and peer["max_dd"] <= .5]
        if not independent:
            continue
        # Senate rule stays independent of the Supervisor's expected outcomes.
        # One nomination per group, with two distinct metric checks.
        senate = max(independent, key=lambda row: (
            (row["net"] / row["initial"]) / (1 + row["max_dd"]),
            row["roi"] if row["roi"] is not None else -1, -row["id"],
        ))
        if senate["net"] <= 0:
            continue
        random = min(peers, key=lambda row: sha256(f"senate-v2:{revision}:{row['id']}".encode()).digest())
        estimate = senate["estimate"]
        eligible_estimate = any(senate["id"] == peer["id"] for peer in valid)
        risk_pass = eligible_estimate and estimate["ruin"] <= .01 and estimate["drawdown_risk"] <= .10
        verdict = ("respaldo del filtro de riesgo" if risk_pass else
                   "riesgo estimado excede el filtro" if eligible_estimate else "estimación no concluyente")
        votes = _votes(senate, peers, delegations)
        proposed[group[0]].append(dict(
            bot_id=senate["id"], strategy=group[0], category=group[1], universe=group[2],
            method=senate["method"], report_id=senate["report_id"], settled=senate["settled"], days=senate["days"],
            net=senate["net"], drawdown=senate["max_dd"], verdict=verdict, votes=votes,
            controls={"arena": arena["id"], "supervisor": supervisor["id"] if supervisor else None,
                      "senate": senate["id"], "senate_with_risk_filter": senate["id"] if risk_pass else None,
                      "random": random["id"]},
        ))
    for candidates in proposed.values():
        candidates.sort(key=lambda row: (
            -sum((vote["vote"] == "apoyo") - (vote["vote"] == "objeción") for vote in row["votes"]),
            -row["days"], -row["settled"], row["bot_id"],
        ))
    # Round-robin across delegations. Additional slots go to distinct method families.
    nominations = []
    families = set()
    for _ in range(MAX_CANDIDATES):
        for strategy in sorted(proposed):
            candidate = next((row for row in proposed[strategy] if (strategy, row["method"]) not in families), None)
            if candidate:
                families.add((strategy, candidate["method"]))
                nominations.append(candidate)
                if len(nominations) == MAX_CANDIDATES:
                    return nominations
    return nominations


def score_controls(rows):
    by_bot = defaultdict(lambda: {"net": 0, "matches": set(), "decisions": 0})
    for row in rows:
        result = by_bot[row.bot_id]
        result["net"] += row.profit_cents
        result["matches"].add(row.match_id)
        result["decisions"] += 1
    return {bot: {**values, "matches": len(values["matches"])} for bot, values in by_bot.items()}
