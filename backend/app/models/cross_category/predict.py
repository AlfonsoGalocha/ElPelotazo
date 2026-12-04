"""Convierte ratings de ataque/defensa + desnivel de categoria en
probabilidades de mercado (1X2, goles, BTTS) via un Poisson bivariado
independiente -- la misma familia de modelo que Dixon-Coles usa para las
5 ligas del MVP, en su version mas simple (sin la correccion de
marcadores bajos), consistente con que esto es un v1 explicitamente mas
ligero, no el motor avanzado completo.

Nunca genera corners/tarjetas (no hay historico fiable de eso para los
equipos de categoria inferior) y nunca genera un mercado si la cobertura
de cualquiera de los dos equipos es insuficiente (tier D) o si el
desnivel de categoria necesario no se pudo estimar.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from scipy.stats import poisson

from backend.app.models.cross_category.rating import TIER_UNKNOWN, TeamRating

MAX_GOALS = 10


@dataclass
class MarketOutput:
    market: str
    selection: str
    probability: float
    confidence: float
    data_quality: float
    uncertainty_low: float
    uncertainty_high: float
    line: float | None = None
    explanation: dict = field(default_factory=dict)


def _poisson_pmf_grid(lam_h: float, lam_a: float):
    hs = [poisson.pmf(h, lam_h) for h in range(MAX_GOALS + 1)]
    as_ = [poisson.pmf(a, lam_a) for a in range(MAX_GOALS + 1)]
    return hs, as_


def expected_goals(rating_home: TeamRating, rating_away: TeamRating, baseline: float, home_adv: float,
                    tier_offset_home: float, tier_offset_away: float, cup_dampening: float = 1.0,
                    tier_dampening: float | None = None):
    """`cup_dampening` < 1 reduce el peso del hueco de calidad POR EQUIPO
    (ataque/defensa) antes de exponenciar; `tier_dampening` (si se da)
    aplica un segundo freno SOLO al desnivel de categoria, que tiene su
    propio error estandar separado (ver tier_offsets.py) y puede
    necesitar mas o menos atenuacion que el hueco por equipo. Si no se
    da, usa el mismo valor que `cup_dampening`. Nunca afecta a la
    ventaja de campo, que es un efecto distinto. Justificado y ajustado
    en validate.py."""
    tier_damp = cup_dampening if tier_dampening is None else tier_dampening
    gap_h = (rating_home.attack - rating_away.defense) * cup_dampening + (tier_offset_home - tier_offset_away) * tier_damp
    gap_a = (rating_away.attack - rating_home.defense) * cup_dampening + (tier_offset_away - tier_offset_home) * tier_damp
    lam_h = baseline * math.exp(gap_h + home_adv)
    lam_a = baseline * math.exp(gap_a)
    return max(lam_h, 0.05), max(lam_a, 0.05)


def _combined_uncertainty(rh: TeamRating, ra: TeamRating, offset_se_home: float, offset_se_away: float) -> float:
    """SE combinado (equipos + desnivel de categoria) propagado a la
    probabilidad -- nunca un intervalo fijo, crece con la falta real de
    evidencia de cualquiera de los dos equipos o del propio desnivel."""
    return math.sqrt(rh.attack_se ** 2 + rh.defense_se ** 2 + ra.attack_se ** 2 + ra.defense_se ** 2
                      + offset_se_home ** 2 + offset_se_away ** 2)


def _confidence_and_quality(rh: TeamRating, ra: TeamRating):
    tiers = {"A": 1.0, "B": 0.75, "C": 0.45}
    quality = min(tiers.get(rh.coverage_tier, 0.0), tiers.get(ra.coverage_tier, 0.0))
    n = min(rh.n_matches, ra.n_matches)
    confidence = min(1.0, n / 25)
    return confidence, quality


def eligible(rh: TeamRating, ra: TeamRating, tier_offset_home, tier_offset_away) -> tuple[bool, str]:
    if rh.coverage_tier == "D" or ra.coverage_tier == "D":
        return False, "evidencia_insuficiente"
    if rh.tier == TIER_UNKNOWN or ra.tier == TIER_UNKNOWN:
        return False, "categoria_desconocida"
    if rh.tier != ra.tier and (tier_offset_home is None or tier_offset_away is None):
        return False, "desnivel_de_categoria_no_estimado"
    return True, "ok"


def predict_match_markets(rh: TeamRating, ra: TeamRating, baseline: float, home_adv: float,
                           tier_offsets: dict, tier_offsets_se: dict, cup_dampening: float = 1.0,
                           tier_dampening: float | None = None) -> list[MarketOutput]:
    ok, reason = eligible(rh, ra, tier_offsets.get(rh.tier), tier_offsets.get(ra.tier))
    if not ok:
        return []

    off_h, off_a = (tier_offsets.get(rh.tier) or 0.0), (tier_offsets.get(ra.tier) or 0.0)
    se_h, se_a = (tier_offsets_se.get(rh.tier) or 0.0), (tier_offsets_se.get(ra.tier) or 0.0)
    lam_h, lam_a = expected_goals(rh, ra, baseline, home_adv, off_h, off_a, cup_dampening, tier_dampening)
    confidence, data_quality = _confidence_and_quality(rh, ra)
    combined_se = _combined_uncertainty(rh, ra, se_h, se_a)

    hs, as_ = _poisson_pmf_grid(lam_h, lam_a)
    p_home = sum(hs[h] * as_[a] for h in range(MAX_GOALS + 1) for a in range(h))
    p_draw = sum(hs[h] * as_[h] for h in range(MAX_GOALS + 1))
    p_away = 1.0 - p_home - p_draw
    p_btts = (1 - math.exp(-lam_h)) * (1 - math.exp(-lam_a))

    outputs = []

    def add(market, selection, p, line=None):
        lo = max(0.0, p - 1.6 * combined_se * p * (1 - p))
        hi = min(1.0, p + 1.6 * combined_se * p * (1 - p))
        outputs.append(MarketOutput(
            market=market, selection=selection, probability=round(p, 4), confidence=round(confidence, 3),
            data_quality=round(data_quality, 3), uncertainty_low=round(lo, 4), uncertainty_high=round(hi, 4),
            line=line, explanation={
                "lambda_home": round(lam_h, 2), "lambda_away": round(lam_a, 2),
                "tier_home": rh.tier, "tier_away": ra.tier,
                "tier_offset_home": round(off_h, 3), "tier_offset_away": round(off_a, 3),
                "coverage_home": rh.coverage_tier, "coverage_away": ra.coverage_tier,
                "n_matches_home": rh.n_matches, "n_matches_away": ra.n_matches,
            },
        ))

    add("home_win", "home", p_home)
    add("draw", "draw", p_draw)
    add("away_win", "away", p_away)
    for line in (1.5, 2.5):
        p_over = 1.0 - poisson.cdf(int(line), lam_h + lam_a)
        add(f"over_{str(line).replace('.', '_')}", "over", p_over, line=line)
    add("btts", "yes", p_btts)
    return outputs
