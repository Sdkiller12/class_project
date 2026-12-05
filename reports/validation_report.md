# Rapport de validation D4 - moteur de règles v0

> **DONNÉES SIMULÉES.** Seuils provisoires (hypothèses), configuration `0.1.0`. Généré par `python -m sim.run_validation`.

## Critères d'acceptation

| Critère | Cible | Mesuré | Résultat | Détail |
|---|---|---|---|---|
| AC-01 | 100 % | 100.00 | OK | 647/647 pas (tolérance 60 s) ; sans tolérance 99.4 % |
| AC-02 | >= 95 % | 100.00 | OK | 2393/2393 pas (tolérance 60 s) ; sans tolérance 99.6 % |
| AC-03 | <= 60 s | 10.00 | OK | délais [0.0, 10.0, 0.0] s |
| AC-04 | 0 | 0 | OK | {"S06": {"parasitic": [], "max_changes_per_min": 1}, "S09": {"parasitic": [], "max_changes_per_min": 1}} |
| AC-05 | 100 % | 100.00 | OK | {"S11": {"gaps": 5, "steps_checked": 95, "violations": 0, "gaps_flagged_insufficient": 5}} |
| AC-06 | >= 85 % | 98.88 | OK | pytest --cov (src/floodguard_risk) |
| AC-07 | < 10 ms | 0.09 | OK | moyenne 0.092 ms, p99 0.233 ms, max 0.952 ms sur 8617 mesures |
| AC-08 | 100 % | 100.00 | OK | 8097/8097 |
| AC-09 | 100 % | 100.00 | OK | 8141/8141 pas sur 16 golden files (implémentation Python de référence) |

Tolérance de détection : 60 s après chaque montée de la vérité terrain (délai de confirmation borné par AC-03). Les valeurs sans tolérance sont données dans la colonne Détail.

## Matrice de confusion (tous scénarios, pas de 10 s)

| Vérité \ Moteur | Normal | Vigilance | Alerte | Danger | Rappel |
|---|---|---|---|---|---|
| Normal | 2594 | 178 | 0 | 0 | 93.6 % |
| Vigilance | 9 | 2125 | 410 | 0 | 83.5 % |
| Alerte | 3 | 8 | 1791 | 311 | 84.8 % |
| Danger | 1 | 0 | 3 | 679 | 99.4 % |

Les erreurs hors diagonale au-dessus de la diagonale sont des sur-estimations (hystérésis de décrue : choix de sûreté NFR-04) ; celles en dessous sont les retards de confirmation.

## Scénarios

| ID | Scénario | Attendu | Niv. max (moteur/vérité) | Changements | Statuts | Rappel >=2 | Rappel 3 | Changements injustifiés | Graphe |
|---|---|---|---|---|---|---|---|---|---|
| S01 | Temps normal | Niveau 0 pendant toute la durée | 0/0 | 0 | NOMINAL | 0/0 | 0/0 | 0 | [PNG](S01.png) |
| S02 | Pluie faible prolongée | Niveau 0 ou 1, aucune alerte | 0/0 | 0 | NOMINAL | 0/0 | 0/0 | 0 | [PNG](S02.png) |
| S03 | Averse brève intense, sans montée | Niveau 1 maximum, retour à 0 | 1/1 | 2 | NOMINAL | 0/0 | 0/0 | 0 | [PNG](S03.png) |
| S04 | Montée lente progressive | Passage 0, 1, 2 avec délai raisonnable | 2/2 | 2 | NOMINAL | 295/295 | 0/0 | 0 | [PNG](S04.png) |
| S05 | Montée rapide avec forte pluie | Niveau 3 atteint, détection <= 1 min | 3/3 | 4 | NOMINAL | 423/423 | 260/260 | 0 | [PNG](S05.png) |
| S06 | Bruit et pics isolés du capteur | Aucun changement dû aux pics | 1/1 | 1 | NOMINAL | 0/0 | 0/0 | 0 | [PNG](S06.png) |
| S07 | Panne du capteur de niveau | Statut dégradé, niveau plafonné à 2 (R-09) | 2/2 | 2 | DEGRADE, NOMINAL | 175/175 | 0/0 | 0 | [PNG](S07.png) |
| S08 | Panne du capteur de pluie | Statut dégradé, niveau fondé sur h et v | 2/2 | 2 | DEGRADE, NOMINAL | 523/523 | 0/0 | 0 | [PNG](S08.png) |
| S09 | Oscillation autour d'un seuil | <= 1 changement/min, pas de clignotement | 2/2 | 2 | NOMINAL | 63/63 | 0/0 | 0 | [PNG](S09.png) |
| S10 | Décrue progressive | Descente cran par cran, avec hystérésis | 3/3 | 4 | NOMINAL | 455/455 | 175/175 | 0 | [PNG](S10.png) |
| S11 | Perte de données (trous de 1 à 5 min) | Niveau maintenu, DONNEES_INSUFFISANTES, jamais abaissé | 2/2 | 3 | DONNEES_INSUFFISANTES, NOMINAL, SANS_MESURE | 273/273 | 0/0 | 0 | [PNG](S11.png) |
| S12 | Montée sans pluie locale (crue amont) | Niveau déterminé par h et v seuls | 3/3 | 4 | NOMINAL | 487/487 | 230/230 | 0 | [PNG](S12.png) |

## Limites

- La vérité terrain applique la définition des niveaux aux signaux réels non bruités : le rapport valide la robustesse dynamique (bruit, pannes, trous, confirmation, hystérésis), pas la pertinence des seuils, qui exige des mesures réelles (banc D7).
- AC-09 ne porte aujourd'hui que sur l'implémentation Python ; la parité ESP32/C++ sera vérifiée avec les mêmes golden files quand le portage existera.
