from __future__ import annotations

import datetime as dt
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session, aliased

from backend.app.api.routes.predictions import _category_cache_for_predictions, _serialize_with_category_cache
from backend.app.db.database import get_db
from backend.app.db.models.core import Competition, Team
from backend.app.db.models.matches import Match
from backend.app.db.models.modeling import ModelVersion, Prediction
from backend.app.normalization.competitions import API_CANDIDATE_COMPETITIONS
from backend.app.prediction.anomaly import best_prediction_per_match, compute_anomaly_flags
from backend.app.schemas.match import MatchFormOut, MatchOut, TeamHeadToHeadOut
from backend.app.schemas.prediction import PredictionOut
from backend.app.services.evaluation_service import fit_edge_reliability_curve

router = APIRouter(prefix="/matches", tags=["matches"])


@router.get("", response_model=list[MatchOut])
def list_matches(
    competition_scope: str | None = Query(None, pattern="^(primary|experimental|all)$"),
    competition_code: str | None = None,
    date_from: dt.date | None = Query(None),
    date_to: dt.date | None = Query(None),
    search: str | None = Query(None, description="Busca por nombre de equipo (local o visitante)"),
    status: str | None = Query(None, description="'scheduled' o 'finished'"),
    limit: int = Query(200, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> list[Match]:
    query = db.query(Match)
    if competition_scope:
        from backend.app.normalization.competitions import competition_scope_codes

        query = query.filter(Match.competition_id.in_(
            db.query(Competition.id).filter(Competition.code.in_(competition_scope_codes(competition_scope)))
        ))
    if competition_code:
        competition = db.query(Competition).filter_by(code=competition_code).one_or_none()
        if competition is None:
            return []
        query = query.filter(Match.competition_id == competition.id)
    if date_from:
        query = query.filter(Match.kickoff_utc >= dt.datetime.combine(date_from, dt.time.min))
    if date_to:
        query = query.filter(Match.kickoff_utc <= dt.datetime.combine(date_to, dt.time.max))
    if status:
        query = query.filter(Match.status == status)
    if search:
        pattern = f"%{search.strip()}%"
        HomeTeam, AwayTeam = aliased(Team), aliased(Team)
        query = (
            query.join(HomeTeam, Match.home_team_id == HomeTeam.id)
            .join(AwayTeam, Match.away_team_id == AwayTeam.id)
            .filter(or_(HomeTeam.canonical_name.ilike(pattern), AwayTeam.canonical_name.ilike(pattern)))
        )
        # Sin filtro de fecha explicito, lo mas util al buscar es lo mas
        # PROXIMO a hoy (pasado o futuro), no el partido mas antiguo del
        # historico (que es lo que daria un simple ORDER BY kickoff_utc ASC).
        # Se ordena en Python (no en SQL) para no depender de funciones de
        # fecha especificas de un motor de BD concreto (SQLite vs Postgres).
        if not date_from and not date_to:
            now = dt.datetime.utcnow()
            candidates = query.all()
            candidates.sort(key=lambda m: abs((m.kickoff_utc - now).total_seconds()))
            return candidates[:limit]
    # Bug real reportado por el usuario: con mas partidos 'finished' desde
    # el inicio de temporada que `limit`, ordenar SIEMPRE ascendente antes
    # de recortar se quedaba con los partidos MAS ANTIGUOS de la
    # temporada (p.ej. agosto/septiembre), nunca con los mas recientes --
    # el filtro "Jugados" de /matches parecia "atascado" meses atras por
    # mucho que pasaran las jornadas. Para partidos YA JUGADOS lo util es
    # lo mas reciente primero; para programados (o sin filtro de estado),
    # lo mas proximo primero sigue siendo correcto.
    if status == "finished":
        return query.order_by(Match.kickoff_utc.desc()).limit(limit).all()
    return query.order_by(Match.kickoff_utc).limit(limit).all()


@router.get("/fixtures/finished", response_model=list[MatchOut])
def finished_fixtures(
    competition_code: str | None = None,
    limit: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[Match]:
    """Fase 4: partidos FINALIZADOS (`Match.status == "finished"`, nunca un
    filtro por fecha -- un partido programado para ayer que no se jugo
    todavia por aplazamiento sigue sin ser "finalizado"). Orden: mas
    reciente primero, para que el Historico muestre lo ultimo jugado
    arriba."""
    query = db.query(Match).filter(Match.status == "finished")
    if competition_code:
        competition = db.query(Competition).filter_by(code=competition_code).one_or_none()
        if competition is None:
            return []
        query = query.filter(Match.competition_id == competition.id)
    return query.order_by(Match.kickoff_utc.desc()).limit(limit).all()


@router.get("/h2h", response_model=TeamHeadToHeadOut)
def get_head_to_head(
    team_a_id: int = Query(...),
    team_b_id: int = Query(...),
    limit: int = Query(10, ge=1, le=20, description="Partidos recientes/H2H a devolver"),
    db: Session = Depends(get_db),
) -> dict:
    """Pedido real del usuario (pagina principal): elegir dos equipos
    cualquiera y ver su cara a cara, sin depender de que haya ya un
    partido concreto en mente (a diferencia de `/matches/{id}/form`, que
    SI parte de un partido real). "Lo mas probable que pase entre ellos"
    solo puede ser una prediccion REAL si existe un partido YA PROGRAMADO
    entre ambos con predicciones ya generadas -- si no, `scheduled_match`
    es `null` (honesto: no hay partido real sobre el que predecir, nunca
    se inventa un enfrentamiento hipotetico)."""
    team_a = db.get(Team, team_a_id)
    team_b = db.get(Team, team_b_id)
    if team_a is None or team_b is None:
        raise HTTPException(status_code=404, detail="Equipo no encontrado")

    now = dt.datetime.utcnow()
    team_a_recent = _recent_finished_matches(db, team_a_id, now, None, limit)
    team_b_recent = _recent_finished_matches(db, team_b_id, now, None, limit)
    h2h = (
        db.query(Match)
        .filter(
            or_(
                and_(Match.home_team_id == team_a_id, Match.away_team_id == team_b_id),
                and_(Match.home_team_id == team_b_id, Match.away_team_id == team_a_id),
            ),
            Match.status == "finished",
        )
        .order_by(Match.kickoff_utc.desc())
        .limit(limit)
        .all()
    )

    scheduled_match = (
        db.query(Match)
        .filter(
            or_(
                and_(Match.home_team_id == team_a_id, Match.away_team_id == team_b_id),
                and_(Match.home_team_id == team_b_id, Match.away_team_id == team_a_id),
            ),
            Match.status == "scheduled",
            Match.kickoff_utc >= now,
        )
        .order_by(Match.kickoff_utc.asc())
        .first()
    )
    scheduled_out = None
    if scheduled_match is not None:
        predictions = db.query(Prediction).filter(Prediction.match_id == scheduled_match.id).all()
        best = best_prediction_per_match(
            {scheduled_match.id: predictions},
            edge_reliability_curve=fit_edge_reliability_curve(db),
        ).get(scheduled_match.id)
        scheduled_out = {
            "match_id": scheduled_match.id,
            "kickoff_utc": scheduled_match.kickoff_utc,
            "competition": scheduled_match.competition,
            "best_prediction": (
                None
                if best is None
                else {
                    "id": best.id,
                    "market": best.market,
                    "line": best.line,
                    "selection": best.selection,
                    "model_probability": best.model_probability,
                    "market_odds": best.market_odds,
                    "edge": best.edge,
                }
            ),
        }

    return {
        "team_a": {
            "team": team_a,
            "recent": [_serialize_form_match(m, team_a_id) for m in team_a_recent],
        },
        "team_b": {
            "team": team_b,
            "recent": [_serialize_form_match(m, team_b_id) for m in team_b_recent],
        },
        "head_to_head": [_serialize_form_match(m, team_a_id) for m in h2h],
        "scheduled_match": scheduled_out,
    }


@router.get("/champions/previews")
def list_champions_previews(
    policy: Literal["verified", "legacy"] = "verified", db: Session = Depends(get_db),
):
    from backend.app.services.prediction_service import champions_preview_selections

    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    fixtures = db.query(Match).join(Competition).filter(
        Competition.code == "champions_league", Match.status == "scheduled",
        Match.kickoff_utc > now, Match.kickoff_utc <= now + dt.timedelta(days=10),
    ).all()
    return champions_preview_selections(db, fixtures, policy=policy)


@router.get("/candidate-opportunities")
def list_candidate_opportunities(days: int = Query(3, ge=1, le=10)):
    """Verified opportunities of competitions forecast on the fly (Champions, AFC Elite, Liga F).

    They come from the same main-page previews; they are kept apart from the stored-forecast
    ranking because their model is a candidate that has not gone through promotion.
    """
    from sqlalchemy.orm import selectinload

    from backend.app.db.database import SessionLocal
    from backend.app.db.models.matches import MatchOdds
    from backend.app.services.response_cache import cached
    from backend.app.services.today_preview import build_today_previews

    def compute():
        session = SessionLocal()
        try:
            now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
            fixtures = session.query(Match).join(Competition).options(
                selectinload(Match.competition), selectinload(Match.home_team), selectinload(Match.away_team),
                selectinload(Match.odds).selectinload(MatchOdds.archived_quote),
            ).filter(Competition.code.in_(API_CANDIDATE_COMPETITIONS), Match.status == "scheduled",
                     Match.kickoff_utc > now, Match.kickoff_utc <= now + dt.timedelta(days=days)).all()
            previews = build_today_previews(session, fixtures, now)
            by_id = {m.id: m for m in fixtures}
            rows = []
            for match_id, preview in previews.items():
                pick = preview.get("opportunity")
                if not pick:
                    continue
                m = by_id[match_id]
                rows.append(dict(
                    match=dict(id=m.id, kickoff_utc=m.kickoff_utc.isoformat() + "Z",
                               competition=dict(code=m.competition.code, name=m.competition.name),
                               home=dict(id=m.home_team_id, name=m.home_team.canonical_name, logo_url=m.home_team.logo_url),
                               away=dict(id=m.away_team_id, name=m.away_team.canonical_name, logo_url=m.away_team.logo_url)),
                    opportunity=pick, eligible=preview["counts"]["eligible"],
                    local_evidence=preview["counts"]["local_evidence"],
                ))
            return sorted(rows, key=lambda row: (row["match"]["kickoff_utc"], -(row["opportunity"].get("ev") or 0)))
        finally:
            session.rollback()
            session.close()

    rows, _ = cached(("candidate-opportunities", days), compute, fresh_seconds=300, max_stale_seconds=1800)
    return rows


@router.get("/today/previews")
def list_today_previews(
    match_ids: list[int] = Query(..., min_length=1, max_length=200), db: Session = Depends(get_db),
):
    from sqlalchemy.orm import selectinload

    from backend.app.db.database import SessionLocal
    from backend.app.db.models.matches import MatchOdds
    from backend.app.services.response_cache import cached
    from backend.app.services.today_preview import build_today_previews

    def compute():
        # On-the-fly forecasts take seconds; the cache serves the last result while this refreshes.
        session = SessionLocal()
        try:
            now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
            fixtures = (session.query(Match).options(
                selectinload(Match.competition), selectinload(Match.odds).selectinload(MatchOdds.archived_quote),
            ).filter(Match.id.in_(match_ids), Match.status == "scheduled",
                     Match.kickoff_utc > now, Match.kickoff_utc <= now + dt.timedelta(days=10)).all())
            return build_today_previews(session, fixtures, now)
        finally:
            session.rollback()
            session.close()

    previews, _ = cached(("today-previews", tuple(sorted(set(match_ids)))), compute, fresh_seconds=300, max_stale_seconds=1800)
    return previews


@router.get("/{match_id}", response_model=MatchOut)
def get_match(match_id: int, db: Session = Depends(get_db)) -> Match | MatchOut:
    match = db.get(Match, match_id)
    if match is None:
        raise HTTPException(status_code=404, detail="Partido no encontrado")
    if match.competition.code in API_CANDIDATE_COMPETITIONS:
        has_odds = any(odd.snapshot_type == "pre_match" and odd.price > 1 for odd in match.odds)
        return MatchOut.model_validate(match).model_copy(update={"has_pre_match_odds": has_odds})
    return match


@router.get("/{match_id}/predictions", response_model=list[PredictionOut])
def get_match_predictions(match_id: int, db: Session = Depends(get_db)) -> list[dict]:
    """Seccion 1/18: cada prediccion del partido lleva sus `anomaly_flags`
    (calculadas contra las DEMAS predicciones de este mismo partido) y la
    que tenga mayor `signal_score` entre las que pasan el filtro duro y no
    tienen CONTRADICCION viene marcada `is_best_prediction=True` -- nunca
    la de mayor probabilidad/edge/cuota en crudo (ver prediction/anomaly.py
    y prediction/ranking.py)."""
    predictions = db.query(Prediction).filter(Prediction.match_id == match_id).all()
    best = best_prediction_per_match(
        {match_id: predictions},
        edge_reliability_curve=fit_edge_reliability_curve(db),
    ).get(match_id)
    category_cache = _category_cache_for_predictions(db, predictions)
    return [
        _serialize_with_category_cache(
            p, category_cache,
            anomaly_flags=compute_anomaly_flags(p, predictions),
            is_best_prediction=(best is not None and p.id == best.id),
        )
        for p in predictions
    ]


@router.get("/{match_id}/cross-category-context")
def get_cross_category_context(match_id: int, db: Session = Depends(get_db)) -> dict:
    """v3.1 fase 2 -- contexto del motor de fuerza entre categorias
    (Copa del Rey hoy) para la ficha del partido: rating/cobertura de
    cada equipo, desnivel de categoria, mezcla con Elo, estado
    experimental y motivo de abstencion si no hay prediccion. Nunca
    toca ninguna fila: si el partido no es de una competicion cruzada
    entre categorias (o no hay prediccion todavia), devuelve
    `available: false` -- el frontend decide si mostrar algo."""
    match = db.get(Match, match_id)
    if match is None:
        raise HTTPException(status_code=404, detail="Partido no encontrado")

    predictions = db.query(Prediction).join(ModelVersion).filter(
        Prediction.match_id == match_id, ModelVersion.dataset_version.like(f"{match.competition.code}:cross_category_v%"),
    ).order_by(Prediction.created_at.desc()).all()

    if predictions:
        # `predictions` esta ordenado por created_at DESC (lo mas reciente
        # primero) -- setdefault se queda con la PRIMERA fila vista por
        # mercado, que es la mas reciente; un dict comprehension normal
        # haria justo lo contrario (la ultima escritura gana, es decir,
        # la mas ANTIGUA en una lista ya ordenada DESC).
        # Mercados de una sola seleccion util (home_win, over_2_5...) se
        # indexan por nombre de mercado; "advances_to_next_round" tiene
        # DOS filas reales (home Y away, ver cross_category_predictions.py)
        # que antes se pisaban entre si con una clave compartida -- ahora
        # ambas se conservan, con clave "mercado:seleccion".
        MULTI_SELECTION_MARKETS = {"advances_to_next_round"}
        by_market: dict[str, Prediction] = {}
        for p in predictions:
            key = f"{p.market}:{p.selection}" if p.market in MULTI_SELECTION_MARKETS else p.market
            by_market.setdefault(key, p)
        latest_version = predictions[0].model_version
        # "home_win" siempre lleva los campos de tier/elo (ver
        # cross_category_predictions.py) -- los mercados de goles/BTTS
        # comparten tier_home/tier_away pero nunca los campos de Elo,
        # asi que nunca se usa un mercado "cualquiera" como muestra.
        explanation = (by_market.get("home_win") or next(iter(by_market.values()))).explanation or {}
        return {
            "available": True, "abstained": False, "model_name": latest_version.name,
            "model_dataset_version": latest_version.dataset_version,
            "generated_at": predictions[0].created_at.isoformat() + "Z",
            "home_team": {"n_matches": explanation.get("n_matches_home"), "tier": explanation.get("tier_home"),
                          "coverage": explanation.get("coverage_home"), "elo": explanation.get("elo_home")},
            "away_team": {"n_matches": explanation.get("n_matches_away"), "tier": explanation.get("tier_away"),
                          "coverage": explanation.get("coverage_away"), "elo": explanation.get("elo_away")},
            "tier_offset_home": explanation.get("tier_offset_home"), "tier_offset_away": explanation.get("tier_offset_away"),
            "elo_blend_weight": explanation.get("elo_blend_weight"),
            "markets": {
                market: {"probability": p.model_probability, "confidence": p.confidence, "data_quality": p.data_quality,
                         "uncertainty_low": p.uncertainty_low, "uncertainty_high": p.uncertainty_high}
                for market, p in by_market.items()
            },
            "validation_note": (latest_version.metrics or {}).get("note"),
            "experimental": latest_version.is_active is not True,
        }

    # Sin prediccion todavia: si es una competicion cruzada conocida
    # (cualquiera en CUP_CONFIG -- Copa del Rey o AFC, nunca una lista
    # separada que se desincronice de la real), calcula en vivo (solo
    # lectura, nunca escribe) por que se abstuvo.
    from backend.app.models.cross_category.predict import eligible
    from backend.app.models.cross_category.rating import TIER_UNKNOWN, global_goal_baseline, rate_team
    from backend.app.models.cross_category.tier_offsets import fit_tier_offsets
    from backend.app.services.cross_category_predictions import CUP_CONFIG

    config = CUP_CONFIG.get(match.competition.code)
    if config is None:
        return {"available": False}
    domestic_codes = config["domestic_codes"]

    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    baseline = global_goal_baseline(db, domestic_codes, now)
    offsets, _, _, _ = fit_tier_offsets(db, match.competition.code, domestic_codes, now)
    rh = rate_team(db, match.home_team_id, now, baseline)
    ra = rate_team(db, match.away_team_id, now, baseline)
    ok, reason = eligible(rh, ra, offsets.get(rh.tier), offsets.get(ra.tier))
    return {
        "available": True, "abstained": not ok, "abstain_reason": None if ok else reason,
        "home_team": {"n_matches": rh.n_matches, "tier": None if rh.tier == TIER_UNKNOWN else rh.tier, "coverage": rh.coverage_tier},
        "away_team": {"n_matches": ra.n_matches, "tier": None if ra.tier == TIER_UNKNOWN else ra.tier, "coverage": ra.coverage_tier},
        "experimental": True,
    }


@router.get("/{match_id}/preview")
def get_match_preview(match_id: int, db: Session = Depends(get_db)):
    from backend.app.services.prediction_service import preview_champions_predictions

    from backend.app.db.database import SessionLocal
    from backend.app.services.response_cache import cached

    if db.get(Match, match_id) is None:
        raise HTTPException(status_code=404, detail="Partido no encontrado")

    def compute():
        # Same on-the-fly forecast; cached like the main-page previews so each visit does not rebuild it.
        session = SessionLocal()
        try:
            return preview_champions_predictions(session, session.get(Match, match_id))
        finally:
            session.rollback()
            session.close()

    preview, _ = cached(("match-preview", match_id), compute, fresh_seconds=300, max_stale_seconds=1800)
    return preview


def _recent_finished_matches(
    db: Session,
    team_id: int,
    before: dt.datetime,
    exclude_match_id: int | None,
    limit: int,
    venue: str | None = None,
) -> list[Match]:
    query = db.query(Match).filter(
        or_(Match.home_team_id == team_id, Match.away_team_id == team_id),
        Match.status == "finished",
        Match.kickoff_utc < before,
    )
    if exclude_match_id is not None:
        query = query.filter(Match.id != exclude_match_id)
    if venue == "home":
        query = query.filter(Match.home_team_id == team_id)
    elif venue == "away":
        query = query.filter(Match.away_team_id == team_id)
    return query.order_by(Match.kickoff_utc.desc()).limit(limit).all()


def _serialize_form_match(match: Match, team_id: int) -> dict:
    is_home = match.home_team_id == team_id
    goals_for = match.home_goals if is_home else match.away_goals
    goals_against = match.away_goals if is_home else match.home_goals
    result = "D" if goals_for == goals_against else ("W" if goals_for > goals_against else "L")
    opponent = match.away_team if is_home else match.home_team
    return {
        "match_id": match.id,
        "kickoff_utc": match.kickoff_utc,
        "opponent": opponent.canonical_name,
        "venue": "home" if is_home else "away",
        "goals_for": goals_for,
        "goals_against": goals_against,
        "result": result,
    }


@router.get("/{match_id}/form", response_model=MatchFormOut)
def get_match_form(
    match_id: int,
    limit: int = Query(5, ge=1, le=10, description="Partidos recientes a devolver por bloque"),
    db: Session = Depends(get_db),
) -> dict:
    """Pedido real del usuario: 'quiero un apartado tipo H2H de como viene
    ese equipo, que suele hacer dentro/fuera de casa' -- forma reciente de
    cada equipo (en general y especificamente en ese rol local/visitante)
    mas el cara a cara historico entre ambos, SOLO con partidos realmente
    'finished' anteriores a este (nunca resultados inventados ni partidos
    todavia sin jugar)."""
    match = db.get(Match, match_id)
    if match is None:
        raise HTTPException(status_code=404, detail="Partido no encontrado")

    home_id, away_id = match.home_team_id, match.away_team_id
    kickoff = match.kickoff_utc
    home_recent = _recent_finished_matches(db, home_id, kickoff, match_id, limit)
    away_recent = _recent_finished_matches(db, away_id, kickoff, match_id, limit)
    home_recent_at_venue = _recent_finished_matches(
        db, home_id, kickoff, match_id, limit, venue="home"
    )
    away_recent_at_venue = _recent_finished_matches(
        db, away_id, kickoff, match_id, limit, venue="away"
    )
    h2h = (
        db.query(Match)
        .filter(
            or_(
                and_(Match.home_team_id == home_id, Match.away_team_id == away_id),
                and_(Match.home_team_id == away_id, Match.away_team_id == home_id),
            ),
            Match.status == "finished",
            Match.id != match_id,
        )
        .order_by(Match.kickoff_utc.desc())
        .limit(limit)
        .all()
    )

    return {
        "home_team": {
            "team": match.home_team,
            "recent": [_serialize_form_match(m, home_id) for m in home_recent],
            "recent_at_venue": [_serialize_form_match(m, home_id) for m in home_recent_at_venue],
        },
        "away_team": {
            "team": match.away_team,
            "recent": [_serialize_form_match(m, away_id) for m in away_recent],
            "recent_at_venue": [_serialize_form_match(m, away_id) for m in away_recent_at_venue],
        },
        "head_to_head": [_serialize_form_match(m, home_id) for m in h2h],
    }
