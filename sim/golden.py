"""Golden files : entrées et sorties figées pour la parité des implémentations (AC-09).

Chaque fichier ``tests/golden/cases/*.json`` contient une suite de pas ``{"in": mesure}`` ou
``{"tick": horodatage}`` et la sortie attendue (niveau, statut, règles citées, indicateurs).
Toute implémentation (Python serveur, C++ ESP32) doit reproduire ces sorties.

* Régénérer (après un changement de règles VOULU et une montée de version) ::

      python -m sim.golden --write

* Vérifier ::

      python -m sim.golden
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from floodguard_risk import Decision, RiskEngine, load_config
from floodguard_risk.config import Config
from floodguard_risk.validation import parse_timestamp

from .scenarios import SCENARIOS, generate

GOLDEN_DIR = Path(__file__).resolve().parents[1] / "tests" / "golden" / "cases"
INDICATOR_TOL = 2e-3
T0 = datetime(2026, 11, 15, 14, 3, 10, tzinfo=UTC)


def _ts(k: int, period: float = 10.0) -> str:
    return (T0 + timedelta(seconds=k * period)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _m(k: int, water: float | None, rain: float | None = 0.0, **extra: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "node_id": "FG-GOLD-01",
        "seq": 100 + k,
        "ts": _ts(k),
        "water_level_cm": water,
        "sensor_status": {"water": "OK", "rain": "OK"},
    }
    if rain is not None:
        payload["rain_mm_h"] = rain
    payload.update(extra)
    return payload


def hand_cases() -> dict[str, tuple[str, list[dict[str, Any]]]]:
    """Cas écrits à la main (TRD annexe B et cas limites)."""
    trd = [
        _m(0, 14.0, 35),
        _m(1, 15.8, 38),
        _m(2, 17.9, 40),
        _m(3, 22.4, 40),
        _m(4, 23.1, 41),
    ]
    outliers = [_m(k, 5.0) for k in range(4)] + [
        _m(4, 25.0),
        _m(5, 5.2),
        _m(6, 26.0),
        _m(7, 26.5),
        _m(8, 26.8),
        _m(9, 27.0),
    ]
    rejected = [
        _m(0, 5.0),
        _m(0, 5.0),  # doublon (V-07)
        {"node_id": "FG-GOLD-01", "seq": 2, "ts": _ts(2)},  # champ manquant (V-02)
        {**_m(3, 5.0), "ts": "2026-11-15 14:03:40"},  # sans fuseau (V-05)
        {**_m(4, 5.0), "sensor_status": {"water": "KO", "rain": "OK"}},  # V-04
        _m(5, 300.0),  # hors plage physique (R-12, valeur écartée)
        _m(6, 5.1),
    ]
    stale = (
        [_m(0, 16.0), _m(1, 16.2), _m(2, 16.1)]
        + [{"tick": _ts(k)} for k in (4, 5, 6)]
        + [_m(7, 16.3)]
    )
    return {
        "trd_annexe_b_s05": ("Exemple du TRD (annexe B) : montée rapide, R-08", trd),
        "r12_outliers": ("R-12 : pic isolé écarté puis 3 écarts de même sens acceptés", outliers),
        "validation_rejects": ("FR-02 : rejets (doublon, champ manquant, fuseau, état)", rejected),
        "r11_stale_ticks": ("R-11 : silence > 3 Ts, niveau maintenu", stale),
    }


def scenario_cases(cfg: Config) -> dict[str, tuple[str, list[dict[str, Any]]]]:
    """Scénarios S01-S12 complets (données SIMULÉES)."""
    out: dict[str, tuple[str, list[dict[str, Any]]]] = {}
    for sc in SCENARIOS:
        steps: list[dict[str, Any]] = []
        for s in generate(sc, cfg):
            if s.payload is None:
                steps.append({"tick": s.ts.strftime("%Y-%m-%dT%H:%M:%SZ")})
            else:
                steps.append(s.payload)
        out[f"scenario_{sc.sid}"] = (f"{sc.sid} - {sc.name} (simulé)", steps)
    return out


def summarize(d: Decision | None) -> dict[str, Any] | None:
    """Partie de la décision figée dans les golden files."""
    if d is None:
        return None
    full = d.to_dict()
    return {
        "level": full["level"],
        "label": full["label"],
        "status": full["status"],
        "level_changed": full["level_changed"],
        "rules": d.rules,
        "indicators": full["indicators"],
    }


def run_steps(steps: Sequence[dict[str, Any]], cfg: Config) -> list[dict[str, Any] | None]:
    """Rejoue une suite de pas dans un moteur neuf et renvoie les sorties résumées."""
    engine = RiskEngine(cfg)
    outputs: list[dict[str, Any] | None] = []
    for step in steps:
        if "tick" in step:
            now = parse_timestamp(step["tick"])
            node = next(iter(engine.node_ids()), "FG-GOLD-01")  # nœud unique par cas
            outputs.append(summarize(engine.tick(node, now)))
        else:
            ts = step.get("ts")
            try:
                now = parse_timestamp(ts)
            except Exception:
                now = T0 + timedelta(days=1)
            outputs.append(summarize(engine.evaluate(step, now=now)))
    return outputs


def write_golden(cfg: Config, directory: Path = GOLDEN_DIR) -> int:
    """(Re)génère les golden files à partir de l'implémentation de référence."""
    directory.mkdir(parents=True, exist_ok=True)
    cases = {**hand_cases(), **scenario_cases(cfg)}
    for name, (desc, steps) in cases.items():
        outs = run_steps(steps, cfg)
        doc = {
            "name": name,
            "description": desc,
            "simulated_data": True,
            "config_version": cfg.version,
            "steps": [
                {("tick" if "tick" in s else "in"): (s.get("tick", s)), "out": o}
                for s, o in zip(steps, outs, strict=True)
            ],
        }
        (directory / f"{name}.json").write_text(
            json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8"
        )
    return len(cases)


def _same(expected: dict[str, Any] | None, got: dict[str, Any] | None) -> bool:
    if expected is None or got is None:
        return expected is got
    for key in ("level", "label", "status", "level_changed", "rules"):
        if expected[key] != got[key]:
            return False
    for key, ev in expected["indicators"].items():
        gv = got["indicators"].get(key)
        if (ev is None) != (gv is None):
            return False
        if ev is not None and abs(float(ev) - float(gv)) > INDICATOR_TOL:
            return False
    return True


def check_golden_file(path: Path, cfg: Config) -> tuple[int, int, list[int]]:
    """Rejoue un golden file : (pas conformes, total, indices non conformes)."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    steps = [({"tick": s["tick"]} if "tick" in s else s["in"]) for s in doc["steps"]]
    outs = run_steps(steps, cfg)
    bad = [
        i for i, (s, o) in enumerate(zip(doc["steps"], outs, strict=True)) if not _same(s["out"], o)
    ]
    return len(steps) - len(bad), len(steps), bad


def check_golden_dir(directory: Path, cfg: Config) -> dict[str, Any]:
    """Vérifie tous les golden files d'un dossier."""
    match = total = files = 0
    failures: dict[str, list[int]] = {}
    for path in sorted(directory.glob("*.json")):
        ok, n, bad = check_golden_file(path, cfg)
        files += 1
        match += ok
        total += n
        if bad:
            failures[path.name] = bad[:10]
    return {"files": files, "match": match, "total": total, "failures": failures}


def main(argv: Sequence[str] | None = None) -> int:
    """Point d'entrée : ``--write`` pour régénérer, sinon vérification."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    cfg = load_config()
    if args.write:
        print(f"{write_golden(cfg)} golden files écrits dans {GOLDEN_DIR}")
        return 0
    res = check_golden_dir(GOLDEN_DIR, cfg)
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res["match"] == res["total"] and res["total"] else 1


if __name__ == "__main__":
    sys.exit(main())
