# Journal des décisions D4

> Toute modification de seuil ou de règle est consignée ici (NFR-09) : date, décision,
> justification. Une modification de seuil impose d'incrémenter `version` dans
> `config/thresholds.yaml` et de régénérer les golden files (`python -m sim.golden --write`).
> Principe appliqué aux ambiguïtés de la spécification : **choisir l'option la plus sûre
> (ne jamais sous-estimer le risque, NFR-04)**.

## Seuils et paramètres provisoires - **HYPOTHÈSES**

| Date | Paramètre | Valeur | Statut | Justification / à confirmer par |
|---|---|---|---|---|
| 2026-12-05 | Niveau d'eau h (cm) | 8 / 15 / 22 | **hypothèse** | TRD §6.2, cuve de test de 30 cm ; D1, D7 (DEP-02) |
| 2026-12-05 | Intensité I (mm/h) | 2,5 / 10 / 30 | **hypothèse** | TRD §6.2 ; revue documentaire A2 |
| 2026-12-05 | Cumul P3 (mm) | 20 / 50 / 100 | **hypothèse** | TRD §6.2 |
| 2026-12-05 | Vitesse v (cm/min) | 0,2 / 0,8 / 2,0 | **hypothèse** | TRD §6.2, maquette |
| 2026-12-05 | k_up, delta, k_down, T_down | 2 / 10 % / 6 / 5 min | **hypothèse** | TRD §6.2 |
| 2026-12-05 | Anti-oscillation | 60 s | **hypothèse** | TRD §6.5 |
| 2026-12-05 | Saut max R-12 | 15 cm, 3 écarts acceptés | **hypothèse** | TRD R-12 |
| 2026-12-05 | Période Ts | 10 s | **hypothèse** | H1 ; D2 (DEP-03) |
| 2026-12-05 | Plage physique niveau d'eau | [-5 ; 60] cm | **hypothèse** | ajoutée par D4 (R-12) ; D1 |
| 2026-12-05 | Plage physique pluie | [0 ; 300] mm/h, [0 ; 500] impulsions/mesure | **hypothèse** | ajoutée par D4 ; D1 |
| 2026-12-05 | Volume d'auget | 0,2 mm/impulsion | **hypothèse** | D1 (DEP-01) |
| 2026-12-05 | Fenêtre d'intensité (impulsions) | 10 min | **hypothèse** | une impulsion en 10 s donnerait 72 mm/h : il faut lisser |
| 2026-12-05 | Pente : points minimum | 6 points couvrant >= 50 s | **hypothèse** | éviter une pente calculée sur 2 points |
| 2026-12-05 | Intégration de `rain_mm_h` sur un trou | plafonnée à 300 s | **hypothèse** | ne pas extrapoler une intensité sur un long silence |
| 2026-12-05 | Tolérance « horodatage futur » | 5 s | **hypothèse** | dérive d'horloge de l'ESP32 |

## Décisions de conception

| # | Date | Décision | Justification |
|---|---|---|---|
| D-001 | 2026-12-05 | Phase 1 = moteur de règles déterministe ; pas d'IA. | Principe directeur du TRD (C1) : explicable, déterministe, testable. |
| D-002 | 2026-12-05 | Modèles en `dataclasses`, moteur sans numpy ni pydantic (PyYAML pour la config). | Portabilité vers le C++ sur ESP32 (NFR-06) ; validation écrite à la main, donc lisible et portable. |
| D-003 | 2026-12-05 | La racine du dépôt `class_project` joue le rôle de `floodguard-d4/`. | Le dépôt GitHub fourni est vide et dédié ; la CI GitHub Actions doit être à la racine. |
| D-004 | 2026-12-05 | Comparaison aux seuils en « >= » (valeur au seuil = niveau atteint), après arrondi à 6 décimales. | Option la plus sûre au seuil exact ; l'arrondi rend la décision insensible aux erreurs flottantes (parité C++). |
| D-005 | 2026-12-05 | Erreurs de structure (champ manquant, type, énumération, fuseau absent, futur, doublon, horodatage non croissant) : **mesure rejetée** (`MESURE_REJETEE`, codes V-01 à V-08), état inchangé. | FR-02. |
| D-006 | 2026-12-05 | Champs inconnus ignorés. `water_level_cm` peut être `null` si le capteur n'est pas `OK`. | Compatibilité ascendante du contrat ; un capteur en panne n'a pas de valeur à donner. |
| D-007 | 2026-12-05 | Valeur **hors plage physique** ou saut > 15 cm : seule la **valeur** est écartée (R-12, qualité `OUTLIER`) ; le reste de la mesure (autre capteur, horodatage) est utilisé. | Ambiguïté entre FR-02 (« rejetée ») et R-12 (« écartée »). Rejeter toute la mesure ferait perdre la pluie et rendrait le comptage des 3 écarts impossible : c'est l'option la plus sûre. |
| D-008 | 2026-12-05 | `seq` inférieur au dernier reçu **avec** un horodatage plus récent = redémarrage du nœud, mesure acceptée (raison `INFO`). | Sinon, un ESP32 redémarré serait rejeté indéfiniment comme « doublon ». |
| D-009 | 2026-12-05 | La pente v est la régression sur 5 min de la série **filtrée par médiane de 3 points** (calculée aussi avec les 2 valeurs qui précèdent la fenêtre). | Un pic isolé ne doit pas créer une fausse « montée rapide » (S06) ; une montée linéaire garde sa pente exacte. |
| D-010 | 2026-12-05 | R-08 : si au moins 2 des 3 dernières valeurs valides sont >= 22 cm, le passage à 3 est **immédiat** (sans k_up ni anti-oscillation). | Lecture conforme au TRD et à son golden file d'exemple (annexe B), et détection plus rapide. |
| D-011 | 2026-12-05 | Hausse sur plusieurs crans d'un coup autorisée (cible = minimum des propositions sur les k_up mesures). L'anti-oscillation s'applique aussi aux hausses, sauf vers 3. | Texte du TRD §6.5 ; la cible minimale est le niveau effectivement confirmé. |
| D-012 | 2026-12-05 | Baisse : proposition < niveau courant **et** h < seuil_eau(niveau courant) × 0,9, pendant k_down mesures **et** T_down minutes consécutives (les deux conditions). Un cran à la fois. | Lecture la plus stricte de FR-06, donc la plus sûre. La marge s'applique au seuil d'eau, même si le niveau vient de la pluie. |
| D-013 | 2026-12-05 | **Aucune baisse sans mesure valide du niveau d'eau** (mode R-09 et R-11). | Extension de C2 : la pluie seule ne suffit pas à juger une décrue. Conséquence : avec un capteur de niveau en panne, le niveau peut rester élevé, d'où le statut `DEGRADE` et l'alerte technique. |
| D-014 | 2026-12-05 | Silence > 3 × Ts : `tick(node_id, now)` renvoie `DONNEES_INSUFFISANTES` (niveau maintenu). À la reprise, les compteurs de confirmation sont remis à zéro. | R-11 / C2 : une décrue ne peut pas être « confirmée » à travers un trou de données. |
| D-015 | 2026-12-05 | Capteur exploitable = état `OK` **et** dernière valeur valide âgée de 3 × Ts au plus. Un pic isolé écarté ne fait pas passer en `DEGRADE`. | Évite des statuts dégradés parasites ; une valeur aberrante persistante finit en R-09. |
| D-016 | 2026-12-05 | R-12 : la référence du saut est la dernière valeur valide si elle a moins de 5 min ; quand les 3 écarts sont acceptés, ces 3 valeurs entrent dans la fenêtre. | Après une longue panne, les nouvelles valeurs ne doivent pas être prises pour des pics ; un changement réel doit être pris en compte vite. |
| D-017 | 2026-12-05 | Pluie : I = `rain_mm_h` si fourni, sinon impulsions sur 10 min ; cumuls à partir des impulsions si présentes, sinon intégration de `rain_mm_h`. Pluie invalide : aucune contribution aux cumuls. | DEP-01 encore ouvert ; les cumuls peuvent être sous-estimés après une panne de pluie (limite connue, R-10 l'encadre). |
| D-018 | 2026-12-05 | Extensions du contrat de sortie : `seq`, `technical_alert`, `indicators.rain_intensity_mm_h` ; qualités `OUTLIER` et `NO_DATA` ; codes de raison `V-xx` (validation), `H-01`/`H-02`/`H-03` (hausse, baisse, anti-oscillation), `INFO`. | FR-07, FR-09 (alerte technique) et traçabilité pour D3 ; à valider avec D3/D5. |
| D-019 | 2026-12-05 | Vérité terrain = définition des niveaux appliquée aux signaux réels **non bruités**, sans confirmation. Rappels calculés avec une tolérance de 60 s après chaque montée de la vérité (valeurs sans tolérance publiées aussi). | La confirmation impose un délai borné par AC-03 ; ce délai ne doit pas compter comme un « danger manqué ». |
| D-020 | 2026-12-05 | Changement « parasite » (AC-04) = hausse vers L alors que la vérité n'atteint pas L dans [t-5 min, t+1 min], ou baisse vers L alors que la vérité est > L. | Définition objective et vérifiable automatiquement. |
| D-021 | 2026-12-05 | En S07, la vérité terrain pendant la panne du capteur de niveau se limite à l'information disponible (pluie, plafond 2). | Comportement attendu du TRD pour S07 : même un expert ne peut pas juger un niveau d'eau invisible. |
| D-022 | 2026-12-05 | Les golden files sont produits par l'implémentation Python de référence et figés. On ne les régénère qu'après un changement de règle voulu et une montée de version. | AC-09 ; base de parité pour le futur portage ESP32. |
| D-023 | 2026-12-05 | Le service HTTP (FR-13, FastAPI) est reporté. | En attente de la réponse de D3 (DEP-05) ; la bibliothèque suffit pour l'intégration. |
| D-024 | 2026-12-05 | La rampe d'approche de S09 est fixée à 0,3 cm/min. | À 1 cm/min, R-05 (montée rapide) se déclenchait, alors que S09 doit tester l'oscillation seule. |
