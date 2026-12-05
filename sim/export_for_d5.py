"""Export de 24 h de décisions SIMULÉES pour le développement du tableau de bord (D5).

Usage ::

    python -m sim.export_for_d5 --out out/d5

Fichiers produits :

* ``decisions_24h.jsonl`` : une décision par ligne (contrat de sortie), une toutes les 10 s,
  plus les décisions ``DONNEES_INSUFFISANTES`` émises pendant un trou de données ;
* ``events_24h.json`` : les événements de changement de niveau (FR-12) ;
* ``sample_decisions.json`` : un petit échantillon lisible (un exemple par situation) ;
* ``README.md`` : description du jeu de données.

TOUTES CES DONNÉES SONT SIMULÉES : elles ne proviennent d'aucun capteur réel.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from floodguard_risk import load_config

from .scenarios import D5_DAY
from .simulate import run_scenario

WARNING = "DONNÉES SIMULÉES - générées par le simulateur D4, aucune mesure réelle"


def export(out: Path) -> dict[str, Any]:
    """Génère les fichiers d'export et renvoie un résumé."""
    cfg = load_config()
    out.mkdir(parents=True, exist_ok=True)
    records = run_scenario(D5_DAY, cfg)

    decisions: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    for r in records:
        if r.decision is None:
            continue
        d = r.decision.to_dict()
        d["simulated"] = True
        decisions.append(d)
        if r.decision.event is not None:
            events.append({**r.decision.event.to_dict(), "simulated": True})

    with (out / "decisions_24h.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        for d in decisions:
            fh.write(json.dumps(d, ensure_ascii=False, separators=(",", ":")) + "\n")

    meta = {
        "warning": WARNING,
        "node_id": decisions[0]["node_id"],
        "start": decisions[0]["ts"],
        "end": decisions[-1]["ts"],
        "sampling_period_s": cfg.sampling_period_s,
        "config_version": cfg.version,
        "engine_version": decisions[0]["engine_version"],
        "decisions": len(decisions),
        "level_changes": len(events),
    }
    (out / "events_24h.json").write_text(
        json.dumps({"meta": meta, "events": events}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    samples: dict[str, dict[str, Any]] = {}
    for d in decisions:
        for key in (f"level_{d['level']}", f"status_{d['status']}"):
            samples.setdefault(key, d)
        if d["level_changed"]:
            samples.setdefault("level_changed", d)
    (out / "sample_decisions.json").write_text(
        json.dumps({"meta": meta, "samples": samples}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (out / "README.md").write_text(_readme(meta, events), encoding="utf-8")
    return meta


def _readme(meta: dict[str, Any], events: Sequence[dict[str, Any]]) -> str:
    lines = [
        "# Jeu de données D4 -> D5 : 24 h simulées",
        "",
        f"> **{WARNING}.** Seuils provisoires (configuration {meta['config_version']}).",
        "",
        f"- Nœud : `{meta['node_id']}` ; période : {meta['start']} -> {meta['end']}",
        f"- {meta['decisions']} décisions (une toutes les {meta['sampling_period_s']:g} s),"
        f" {meta['level_changes']} changements de niveau",
        "- Format : contrat de sortie D4 (voir `docs/contrat_interface.md`), une décision JSON"
        " par ligne dans `decisions_24h.jsonl`.",
        "- Situations couvertes : temps calme, pic de capteur isolé, pluie croissante, montée"
        " rapide jusqu'au niveau 3 (Danger), décrue cran par cran, panne du capteur de pluie"
        " (statut `DEGRADE`), trou de données de 4 min (statut `DONNEES_INSUFFISANTES`),"
        " panne du capteur de niveau.",
        "- Couleurs et pictogrammes : à fixer côté D5 ; D4 fournit `level` (0-3) et `label`.",
        "",
        "## Changements de niveau",
        "",
        "| Heure (UTC) | Ancien | Nouveau | Règles |",
        "|---|---|---|---|",
    ]
    for e in events:
        lines.append(f"| {e['ts']} | {e['previous_level']} | {e['new_level']} | {e['cause']} |")
    lines.append("")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """Point d'entrée en ligne de commande."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("out/d5"))
    args = parser.parse_args(argv)
    meta = export(args.out)
    print(json.dumps(meta, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
