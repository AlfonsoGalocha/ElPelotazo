"""Evolucion del Centro de Bots (Fase 5): propuestas de un solo parametro,
nunca mutan al padre, aprobar crea un hijo real con linaje. Igual que
`test_bot_center_champion.py`, los informes del Supervisor se insertan
directamente con el payload exacto que se quiere probar."""

from datetime import timedelta

from backend.app.db.models.bot_center import BotConfig, EvolutionProposal, SupervisorReport
from backend.app.services.bot_center_engine import BotCenterError, create_bot, start_bot
from backend.app.services.bot_center_evolution import (
    approve_evolution_proposal, bot_lineage, propose_evolution_variants, reject_evolution_proposal,
)
from backend.tests.unit.test_bot_center import NOW


def _make_bot(db, name, *, capital_method="fixed", capital_method_params=None, exposure_rules=None):
    bot, config, ledger = create_bot(
        db, name=name, family="static", strategy="original", band="1.35-1.50", capital_method=capital_method,
        capital_method_params=capital_method_params or {"stake_cents": 1000}, initial_capital_cents=300_000,
        exposure_rules=exposure_rules, now=NOW,
    )
    start_bot(db, bot.id, now=NOW)
    return bot, config, ledger


def _report(db, bot, *, state="elite", n=400, drawdown_ratio=0.1, isolated_dependency=False, roi=0.2,
           correlation_adjustment=0.0):
    payload = {
        "state": state, "n": n, "z_full": 3.0, "z_out_of_sample": 3.0, "correlation_adjustment": correlation_adjustment,
        "drawdown_ratio": drawdown_ratio, "isolated_dependency": isolated_dependency, "roi": roi, "hit_rate": 0.6,
    }
    report = SupervisorReport(run_at=NOW, scope=f"bot:{bot.id}", report_type="state_classification",
                              payload=payload, created_at=NOW)
    db.add(report)
    db.flush()
    return report


def test_propone_limite_de_exposicion_cuando_no_hay_y_el_drawdown_es_apreciable(db_session):
    db = db_session
    bot, _, _ = _make_bot(db, "Sin limite de exposicion", exposure_rules=None)
    _report(db, bot, drawdown_ratio=0.25)

    proposals = propose_evolution_variants(db, now=NOW)
    assert len(proposals) == 1
    proposal = proposals[0]
    assert proposal.parent_bot_id == bot.id
    assert "exposure_rules" in proposal.parameter_diff
    assert proposal.parameter_diff["exposure_rules"]["max_stake_fraction_per_match"] == 0.05
    assert proposal.status == "proposed"


def test_no_propone_limite_de_exposicion_si_ya_existe_o_drawdown_bajo(db_session):
    """Usa `capital_method="reserve"` en ambos para no disparar ademas la
    heuristica de reserva (spec 7, heuristica 3) -- esta prueba aisla
    solo la heuristica de limite de exposicion."""
    db = db_session
    con_limite, _, _ = _make_bot(db, "Ya tiene limite", capital_method="reserve",
                                 capital_method_params={"base_stake_cents": 1000, "reserve_fraction": 0.3},
                                 exposure_rules={"max_stake_fraction_per_match": 0.1})
    _report(db, con_limite, drawdown_ratio=0.3)
    bajo_drawdown, _, _ = _make_bot(db, "Drawdown bajo", capital_method="reserve",
                                    capital_method_params={"base_stake_cents": 1000, "reserve_fraction": 0.3})
    _report(db, bajo_drawdown, drawdown_ratio=0.05)

    proposals = propose_evolution_variants(db, now=NOW)
    assert proposals == []


def test_propone_perfil_cai_mas_prudente_por_dependencia_aislada(db_session):
    db = db_session
    bot, _, _ = _make_bot(db, "CAI intensivo dependiente", capital_method="cai",
                          capital_method_params={"profile": 2})
    _report(db, bot, isolated_dependency=True, drawdown_ratio=0.1)

    proposals = propose_evolution_variants(db, now=NOW)
    assert len(proposals) == 1
    assert proposals[0].parameter_diff["capital_method_params"]["profile"] == 1


def test_no_propone_perfil_cai_mas_prudente_si_ya_es_el_mas_prudente(db_session):
    db = db_session
    bot, _, _ = _make_bot(db, "CAI ya prudente", capital_method="cai", capital_method_params={"profile": 0})
    _report(db, bot, isolated_dependency=True)

    assert propose_evolution_variants(db, now=NOW) == []


def test_propone_configuracion_de_reserva_para_metodo_fijo_sin_reserva(db_session):
    db = db_session
    bot, _, _ = _make_bot(db, "Fijo sin reserva", capital_method="fixed",
                          capital_method_params={"stake_cents": 1500})
    _report(db, bot, drawdown_ratio=0.0)  # el heuristico de reserva no exige drawdown apreciable

    proposals = propose_evolution_variants(db, now=NOW)
    assert len(proposals) == 1
    diff = proposals[0].parameter_diff
    assert diff["capital_method"] == "reserve"
    assert diff["capital_method_params"]["base_stake_cents"] == 1500
    assert diff["capital_method_params"]["reserve_fraction"] == 0.3


def test_solo_una_propuesta_abierta_por_bot_padre_a_la_vez(db_session):
    db = db_session
    bot, _, _ = _make_bot(db, "Candidato multiple", capital_method="cai", capital_method_params={"profile": 2})
    _report(db, bot, isolated_dependency=True, drawdown_ratio=0.4)  # cumple varias heuristicas a la vez

    first = propose_evolution_variants(db, now=NOW)
    assert len(first) == 1  # solo la PRIMERA heuristica aplicable, nunca varias de golpe
    second = propose_evolution_variants(db, now=NOW + timedelta(hours=1))
    assert second == []  # ya hay una propuesta abierta para ese padre


def test_bots_sin_evidencia_suficiente_nunca_generan_propuestas(db_session):
    db = db_session
    bot, _, _ = _make_bot(db, "Experimental")
    _report(db, bot, state="experimental", n=10, drawdown_ratio=0.5)
    assert propose_evolution_variants(db, now=NOW) == []


def test_aprobar_crea_un_hijo_real_sin_mutar_al_padre(db_session):
    db = db_session
    parent, parent_config, _ = _make_bot(db, "Padre elite", exposure_rules=None)
    _report(db, parent, drawdown_ratio=0.25)
    [proposal] = propose_evolution_variants(db, now=NOW)
    original_params = dict(parent_config.capital_method_params)

    child, approved = approve_evolution_proposal(db, proposal.id, reviewed_by="alfonso", now=NOW + timedelta(hours=1))
    db.refresh(parent_config)
    assert parent_config.capital_method_params == original_params  # el padre NUNCA se toca
    assert approved.status == "approved"
    assert approved.child_bot_id == child.id

    child_config = db.get(BotConfig, child.current_config_id)
    assert child_config.parent_bot_id == parent.id
    assert child_config.generation == parent_config.generation + 1
    assert child_config.exposure_rules == {"max_stake_fraction_per_match": 0.05}
    assert child.status == "active"  # activar no es promocionar, pero ya compite prospectivamente


def test_aprobar_dos_veces_la_misma_propuesta_falla(db_session):
    db = db_session
    bot, _, _ = _make_bot(db, "Doble aprobacion")
    _report(db, bot, drawdown_ratio=0.3)
    [proposal] = propose_evolution_variants(db, now=NOW)
    approve_evolution_proposal(db, proposal.id, reviewed_by="alfonso", now=NOW)
    try:
        approve_evolution_proposal(db, proposal.id, reviewed_by="alfonso", now=NOW)
        assert False, "deberia haber lanzado BotCenterError"
    except BotCenterError:
        pass


def test_rechazar_no_crea_ningun_bot(db_session):
    db = db_session
    bot, _, _ = _make_bot(db, "Rechazado")
    _report(db, bot, drawdown_ratio=0.3)
    [proposal] = propose_evolution_variants(db, now=NOW)
    rejected = reject_evolution_proposal(db, proposal.id, reviewed_by="alfonso", review_note="no por ahora")
    assert rejected.status == "rejected"
    assert rejected.child_bot_id is None


def test_bot_lineage_sigue_la_cadena_de_padres(db_session):
    db = db_session
    parent, _, _ = _make_bot(db, "Abuelo", exposure_rules=None)
    _report(db, parent, drawdown_ratio=0.25)
    [proposal] = propose_evolution_variants(db, now=NOW)
    child, _ = approve_evolution_proposal(db, proposal.id, reviewed_by="alfonso", now=NOW)

    chain = bot_lineage(db, child.id)
    assert [link["bot_id"] for link in chain] == [child.id, parent.id]
    assert chain[0]["parent_bot_id"] == parent.id
    assert chain[1]["parent_bot_id"] is None
