"""Partial pooling bayesiano real (empirico, no MCMC -- no hay pymc/
numpyro/stan instalados en esta imagen, ver nota al final) de 2 niveles:
equipo -> grupo (division en Copa del Rey, pais en AFC) -> global.

A diferencia del shrinkage de `rating.py::rate_team` (que encoge cada
equipo hacia la media de SU PROPIA competicion con un peso FIJO,
K=8 partidos-equivalente, elegido a mano), aqui los componentes de
varianza (cuanto varian los equipos DENTRO de un grupo, y cuanto varian
los grupos ENTRE si) se ESTIMAN de los datos reales (estimador de
momentos, el mismo tipo de calculo que usa meta-analisis de efectos
aleatorios) -- un equipo con poco historico no recibe una confianza
artificial: su propio peso de encogimiento (`B_team`) cae exactamente
en proporcion a cuanta varianza de muestreo tiene su propia estimacion.

Reutilizable para cualquier agrupacion: Copa del Rey (equipo -> tier de
division) o AFC Champions League Elite (equipo -> pais) pasando un
`group_of(team_id, as_of) -> group_key | None` distinto.

Nota sobre MCMC: esta imagen no tiene pymc/numpyro/stan instalados (se
comprobo antes de escribir esto). El estimador de momentos de abajo es
la version de forma cerrada EXACTA del modelo normal-normal jerarquico
de 2 niveles cuando los componentes de varianza son conocidos --
converge al mismo resultado que un muestreador MCMC con prior no
informativo en el limite de muestra grande, pero no da un intervalo de
credibilidad completo (solo media + varianza posterior), y asume
normalidad en vez de muestrear la verdadera posterior. Ver seccion
"Que falta" del informe de esta fase para la version completa.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass
from typing import Callable

import numpy as np
from sqlalchemy.orm import Session

from backend.app.models.cross_category.rating import TeamRating, _coverage_tier, _team_competition_history


@dataclass
class HierarchicalRating:
    team_id: int
    n_matches: int
    group: object | None
    attack: float
    defense: float
    attack_var: float
    defense_var: float
    group_weight: float  # B_group aplicado (0 = pura media global, 1 = pura media del grupo)
    team_weight: float    # B_team aplicado (0 = pura media del grupo, 1 = puro dato propio)


def _raw_team_stats(db: Session, team_ids: set[int], as_of: dt.datetime, baseline_goals: float):
    """gf/ga medios (crudos, SIN encoger) y n por equipo -- mismo origen
    de datos que rating.py::rate_team pero sin aplicar su shrinkage fijo."""
    stats = {}
    for team_id in team_ids:
        rows = _team_competition_history(db, team_id, as_of)
        n = len(rows)
        if n == 0:
            continue
        gf, ga = [], []
        for m, _ in rows:
            is_home = m.home_team_id == team_id
            gf.append(m.home_goals if is_home else m.away_goals)
            ga.append(m.away_goals if is_home else m.home_goals)
        gf, ga = np.array(gf, dtype=float), np.array(ga, dtype=float)
        attack_raw = float(np.log((gf.mean() + 0.5) / (baseline_goals + 0.5)))
        defense_raw = float(np.log((ga.mean() + 0.5) / (baseline_goals + 0.5)))
        # Varianza de muestreo de esa media (aprox. Poisson: var(goles)=media),
        # propagada a escala log via el metodo delta.
        attack_var = max(gf.var(ddof=1) if n > 1 else gf.mean(), 0.25) / n / max(gf.mean(), 0.5) ** 2
        defense_var = max(ga.var(ddof=1) if n > 1 else ga.mean(), 0.25) / n / max(ga.mean(), 0.5) ** 2
        stats[team_id] = {"attack": attack_raw, "defense": defense_raw,
                           "attack_var": attack_var, "defense_var": defense_var, "n": n}
    return stats


def _between_group_variance(group_means, group_vars, group_sizes):
    """Estimador de momentos (tipo DerSimonian-Laird) de la varianza
    ENTRE grupos, corrigiendo la varianza de muestreo DENTRO de cada
    grupo -- nunca negativo (se trunca a 0: "no hay evidencia de
    diferencia real entre grupos" es un resultado valido, no se fuerza)."""
    k = len(group_means)
    if k < 2:
        return 0.0
    weights = np.array([1 / max(v, 1e-6) for v in group_vars])
    weighted_mean = float(np.sum(weights * np.array(group_means)) / np.sum(weights))
    q = float(np.sum(weights * (np.array(group_means) - weighted_mean) ** 2))
    dof = k - 1
    c = float(np.sum(weights) - np.sum(weights ** 2) / np.sum(weights))
    if c <= 0:
        return 0.0
    return max(0.0, (q - dof) / c)


def fit_hierarchical_ratings(db: Session, team_ids: set[int], as_of: dt.datetime, baseline_goals: float,
                              group_of: Callable[[int], object | None]) -> dict[int, HierarchicalRating]:
    """2 niveles: equipo -> grupo -> global. `group_of(team_id)` debe
    devolver la clave de grupo de ese equipo (p.ej. su tier de division,
    o su pais) o None si no se puede determinar (ese equipo queda sin
    rating jerarquico, nunca con un grupo inventado)."""
    raw = _raw_team_stats(db, team_ids, as_of, baseline_goals)
    groups: dict[object, list[int]] = defaultdict(list)
    for team_id in raw:
        g = group_of(team_id)
        if g is not None:
            groups[g].append(team_id)

    results: dict[int, HierarchicalRating] = {}
    for field_name in ("attack", "defense"):
        # Nivel 1: media cruda de cada grupo (ponderada por precision de cada equipo).
        group_mean, group_mean_var = {}, {}
        for g, members in groups.items():
            vals = np.array([raw[t][field_name] for t in members])
            vars_ = np.array([raw[t][f"{field_name}_var"] for t in members])
            weights = 1 / np.maximum(vars_, 1e-6)
            group_mean[g] = float(np.sum(weights * vals) / np.sum(weights))
            group_mean_var[g] = float(1 / np.sum(weights))

        tau2_group = _between_group_variance(list(group_mean.values()), list(group_mean_var.values()),
                                               [len(groups[g]) for g in group_mean])
        global_weights = np.array([1 / max(group_mean_var[g] + tau2_group, 1e-6) for g in group_mean])
        global_mean = (float(np.sum(global_weights * np.array(list(group_mean.values()))) / np.sum(global_weights))
                       if group_mean else 0.0)

        group_shrunk = {}
        for g in group_mean:
            b_group = tau2_group / (tau2_group + group_mean_var[g]) if (tau2_group + group_mean_var[g]) > 0 else 0.0
            group_shrunk[g] = global_mean + b_group * (group_mean[g] - global_mean)

        # Nivel 2: cada equipo, encogido hacia la media YA ENCOGIDA de su grupo.
        for g, members in groups.items():
            team_vals = np.array([raw[t][field_name] for t in members])
            team_vars = np.array([raw[t][f"{field_name}_var"] for t in members])
            tau2_team = _between_group_variance(list(team_vals), list(team_vars), None) if len(members) > 1 else 0.0
            for t in members:
                b_team = tau2_team / (tau2_team + raw[t][f"{field_name}_var"]) if (tau2_team + raw[t][f"{field_name}_var"]) > 0 else 0.0
                shrunk = group_shrunk[g] + b_team * (raw[t][field_name] - group_shrunk[g])
                if t not in results:
                    results[t] = HierarchicalRating(t, raw[t]["n"], g, 0.0, 0.0, 0.0, 0.0,
                                                      tau2_group / (tau2_group + group_mean_var[g]) if (tau2_group + group_mean_var[g]) > 0 else 0.0,
                                                      b_team)
                setattr(results[t], field_name, shrunk)
                setattr(results[t], f"{field_name}_var", raw[t][f"{field_name}_var"] * (1 - b_team))
    return results


def as_team_rating(hr: HierarchicalRating, tier: int) -> TeamRating:
    """Adaptador para reutilizar predict.py::predict_match_markets (y
    por tanto todo el Poisson/Elo/dampening ya validado) directamente
    con ratings jerarquicos, en vez de duplicar esa logica."""
    return TeamRating(
        team_id=hr.team_id, n_matches=hr.n_matches, tier=tier, attack=hr.attack, defense=hr.defense,
        attack_se=float(np.sqrt(max(hr.attack_var, 1e-6))), defense_se=float(np.sqrt(max(hr.defense_var, 1e-6))),
        coverage_tier=_coverage_tier(hr.n_matches), last_match_at=None,
    )
