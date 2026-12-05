# FloodGuard CI - D4 : classification du risque d'inondation

Projet de classe L3 IMERTEL 2026-2027, département **D4 « Classification du risque et
traitement intelligent »**. Référence : `TRD_D4_FloodGuard_CI.pdf` / `.tex`.

Le module reçoit les mesures d'un nœud ESP32 (niveau d'eau, pluie, état des capteurs). Il renvoie
un **niveau de risque sur 4 niveaux** (0 Normal, 1 Vigilance, 2 Alerte, 3 Danger) **avec la
justification** de la décision. La version 0 est un **moteur de règles déterministe,
explicable et testable** (pas d'IA).

> ⚠️ Les seuils de `config/thresholds.yaml` sont des **hypothèses provisoires**. Toutes les
> données du dépôt (scénarios, golden files, export D5) sont **simulées**.

## Installation

Il faut Python 3.11 ou plus récent.

```bash
python -m venv .venv
# Windows : .venv\Scripts\activate    Linux/macOS : source .venv/bin/activate
pip install -e ".[dev]"
```

## Commandes

| But | Commande |
|---|---|
| Tests et couverture (AC-06) | `pytest --cov --cov-report=term-missing --cov-report=json:reports/coverage.json` |
| Qualité | `ruff check . && ruff format --check . && mypy` |
| Rapport de validation (AC-01 à AC-09, graphes PNG) | `python -m sim.run_validation --out reports --check` |
| Export de 24 h simulées pour D5 | `python -m sim.export_for_d5 --out out/d5` |
| Vérifier les golden files | `python -m sim.golden` |
| Régénérer les golden files (changement de règle voulu) | `python -m sim.golden --write` |

Le rapport est écrit dans [`reports/validation_report.md`](reports/validation_report.md), avec
un graphe par scénario (`reports/S01.png` ... `S12.png`).

## Exemple d'appel du moteur

```python
from floodguard_risk import RiskEngine, load_config

engine = RiskEngine(load_config())  # config/thresholds.yaml (ou $FLOODGUARD_CONFIG)
decision = engine.evaluate(
    {
        "node_id": "FG-NODE-01",
        "seq": 10452,
        "ts": "2026-11-15T14:03:10Z",
        "water_level_cm": 18.4,
        "rain_mm_h": 12.0,
        "sensor_status": {"water": "OK", "rain": "OK"},
    }
)
print(decision.level, decision.label, decision.status)  # 0 NORMAL NOMINAL (confirmation 1/2)
for r in decision.reasons:
    print(r.rule, r.text)
print(decision.to_dict())  # JSON du contrat de sortie

# Sans mesure depuis plus de 3 x Ts : niveau maintenu, statut DONNEES_INSUFFISANTES
engine.tick("FG-NODE-01", now=...)
```

La première mesure renvoie encore 0 : une hausse doit être confirmée sur 2 mesures
consécutives (FR-05). Le passage au niveau 3 est immédiat dès que 2 des 3 dernières mesures
dépassent le seuil de danger (R-08).

## Organisation

```
config/thresholds.yaml        seuils et paramètres versionnés (hypothèses)
src/floodguard_risk/
  models.py                   contrats d'entrée/sortie (dataclasses)
  config.py                   chargement + vérification du YAML
  validation.py               contrôles des entrées (codes V-01 à V-08)
  features.py                 médiane, pente, sommes glissantes
  rules.py                    règles R-01 à R-10 (fonction pure)
  hysteresis.py               confirmation, hystérésis, anti-oscillation
  engine.py                   orchestration avec état, R-11, R-12
sim/
  scenarios.py                simulateur + 12 scénarios + vérité terrain
  simulate.py                 exécution d'un scénario dans le moteur
  run_validation.py           rapport de validation
  golden.py                   génération / contrôle des golden files
  export_for_d5.py            jeu de 24 h simulées pour D5
tests/unit, tests/scenarios, tests/golden
docs/                         niveaux, contrat, décisions, questions aux départements
out/d5/                       export pour D5 (données simulées)
reports/                      rapport de validation
```

Le moteur ne dépend que de la bibliothèque standard et de PyYAML : il reste portable en C++
pour l'ESP32 (NFR-06). numpy, pandas et matplotlib ne servent qu'à la simulation et au rapport.

## Documents

- [Définition des 4 niveaux](docs/niveaux_de_risque.md) (à valider par le chef de projet)
- [Contrat d'interface](docs/contrat_interface.md)
- [Journal des décisions](docs/decisions.md)
- [Questions aux autres départements](docs/questions_departements.md)

## Changer un seuil

1. Modifier `config/thresholds.yaml` et incrémenter `version`.
2. Ajouter une ligne dans `docs/decisions.md` (ancienne valeur, nouvelle valeur, justification, scénario concerné).
3. `python -m sim.golden --write`, puis `pytest` et `python -m sim.run_validation --check`.
4. Ouvrir une demande de fusion relue par un autre membre de D4.
