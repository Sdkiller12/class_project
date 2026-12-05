# Les 4 niveaux de risque - FloodGuard CI (D4)

> **Statut : PROPOSITION à faire valider par le chef de projet et l'encadreur (action A1).**
> Une fois validée, cette définition est l'unique référence pour D4, D5 et D6.
> Les seuils cités sont **provisoires** (hypothèses, configuration `0.1.0`, cuve de test de 30 cm).

## Tableau des niveaux

| N | Libellé (`label`) | Signification | Conséquence attendue | Réponse proposée à D6 (à valider) |
|---|---|---|---|---|
| 0 | `NORMAL` | Aucun risque identifié. | Fonctionnement courant, aucune action. | Voyant **vert** ; surveillance seule. |
| 1 | `VIGILANCE` | Conditions défavorables (pluie intense, niveau en hausse), évolution à surveiller. | Les responsables suivent l'évolution ; pas d'action pour le public. | Voyant **jaune** ; mention sur le tableau de bord ; pas de sirène. |
| 2 | `ALERTE` | Risque réel : montée d'eau significative ou forte pluie avec montée. | Préparer une évacuation ou une protection ; prévenir les responsables. | Voyant **orange** ; notification à distance ; pas de sirène (à confirmer). |
| 3 | `DANGER` | Inondation imminente ou en cours. | Mise en sécurité immédiate des personnes. | Voyant **rouge** ; **sirène** ; notification prioritaire. |

## Quand le niveau est déclenché (résumé des règles, voir TRD §6.3)

| Niveau | Déclenché par (seuils provisoires) |
|---|---|
| 1 Vigilance | niveau d'eau h ≥ 8 cm **ou** intensité de pluie I ≥ 10 mm/h **ou** cumul 3 h P3 ≥ 50 mm |
| 2 Alerte | h ≥ 15 cm **ou** P3 ≥ 100 mm **ou** (I ≥ 10 mm/h **et** montée v ≥ 0,8 cm/min) **ou** (vigilance **et** montée rapide v ≥ 0,8 cm/min) |
| 3 Danger | h ≥ 22 cm (confirmé sur 2 des 3 dernières mesures, passage immédiat) **ou** (alerte **et** montée rapide v ≥ 0,8 cm/min) |

Le niveau n'est **jamais inférieur** à celui que donne la seule hauteur d'eau (R-07).

## Stabilité (évite la sirène qui s'allume et s'éteint en boucle)

- **Montée** : confirmée sur 2 mesures consécutives (20 s) ; passage à 3 immédiat (R-08).
- **Descente** : un seul cran à la fois. Il faut que le niveau d'eau reste 10 % sous le seuil du niveau courant pendant au moins 5 minutes (et 6 mesures).
- **Au plus un changement par minute**, sauf une montée vers Danger.
- **Données manquantes** : le niveau est **maintenu, jamais abaissé** ; statut `DONNEES_INSUFFISANTES` et alerte technique.
- **Capteur en panne** : statut `DEGRADE` ; sans capteur de niveau, le calcul se fait sur la pluie seule et plafonne à Alerte. Le niveau n'est alors jamais abaissé (D-013).

## Points à trancher avec D6

1. La sirène sonne-t-elle seulement au niveau 3, ou aussi au niveau 2 ?
2. Règle d'acquittement : un opérateur peut-il couper la sirène ? Si oui, faut-il la réarmer quand le niveau remonte ?
3. Que doit afficher le matériel quand le statut vaut `DONNEES_INSUFFISANTES` (alerte technique) ?
