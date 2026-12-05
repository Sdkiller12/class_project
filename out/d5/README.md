# Jeu de données D4 -> D5 : 24 h simulées

> **DONNÉES SIMULÉES - générées par le simulateur D4, aucune mesure réelle.** Seuils provisoires (configuration 0.1.0).

- Nœud : `FG-SIM-01` ; période : 2026-11-02T06:00:00Z -> 2026-11-03T06:00:00Z
- 8638 décisions (une toutes les 10 s), 6 changements de niveau
- Format : contrat de sortie D4 (voir `docs/contrat_interface.md`), une décision JSON par ligne dans `decisions_24h.jsonl`.
- Situations couvertes : temps calme, pic de capteur isolé, pluie croissante, montée rapide jusqu'au niveau 3 (Danger), décrue cran par cran, panne du capteur de pluie (statut `DEGRADE`), trou de données de 4 min (statut `DONNEES_INSUFFISANTES`), panne du capteur de niveau.
- Couleurs et pictogrammes : à fixer côté D5 ; D4 fournit `level` (0-3) et `label`.

## Changements de niveau

| Heure (UTC) | Ancien | Nouveau | Règles |
|---|---|---|---|
| 2026-11-02T18:01:50Z | 0 | 1 | R-01, R-03, R-04, H-01 |
| 2026-11-02T20:07:50Z | 1 | 2 | R-01, R-03, R-02, R-04, H-01 |
| 2026-11-02T20:25:00Z | 2 | 3 | R-01, R-03, R-02, R-04, R-08 |
| 2026-11-02T22:35:20Z | 3 | 2 | R-01, R-03, R-02, H-02 |
| 2026-11-02T23:39:30Z | 2 | 1 | R-01, R-03, H-02 |
| 2026-11-03T02:09:00Z | 1 | 0 | R-01, R-03, H-02 |
