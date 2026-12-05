"""Exécution d'un scénario simulé à travers le moteur (données SIMULÉES)."""

from __future__ import annotations

from dataclasses import dataclass

from floodguard_risk import Decision, RiskEngine
from floodguard_risk.config import Config

from .scenarios import SIM_NODE, Scenario, Step, generate


@dataclass
class Record:
    """Résultat d'un pas : vérité terrain, décision du moteur (ou maintien pendant un trou)."""

    step: Step
    level: int
    status: str
    rules: list[str]
    changed: bool
    decision: Decision | None


def run_scenario(sc: Scenario, cfg: Config) -> list[Record]:
    """Rejoue un scénario dans un moteur neuf et renvoie un enregistrement par pas ``Ts``.

    Pendant un trou de données, le moteur est interrogé par :meth:`RiskEngine.tick` ; s'il
    ne signale rien (silence < 3 x Ts), le niveau affiché est le niveau courant.
    """
    engine = RiskEngine(cfg)
    records: list[Record] = []
    for step in generate(sc, cfg):
        if step.payload is None:
            decision = engine.tick(SIM_NODE, step.ts)
            state = engine.state(SIM_NODE)
            level = state.level if state else 0
            if decision is None:
                records.append(Record(step, level, "SANS_MESURE", [], False, None))
                continue
        else:
            decision = engine.evaluate(step.payload, now=step.ts)
        records.append(
            Record(
                step=step,
                level=decision.level,
                status=decision.status.value,
                rules=decision.rules,
                changed=decision.level_changed,
                decision=decision,
            )
        )
    return records
