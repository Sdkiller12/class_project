# Contrat d'interface D4 (v0.1.0) - proposition à valider avec D2, D3, D5, D6

## Entrée : une mesure (JSON)

```json
{
  "node_id": "FG-NODE-01",
  "seq": 10452,
  "ts": "2026-12-15T14:03:10Z",
  "water_level_cm": 18.4,
  "rain_mm_h": 12.0,
  "rain_pulses": 3,
  "sensor_status": {"water": "OK", "rain": "OK"},
  "battery_v": 3.92
}
```

| Champ | Type | Obligatoire | Règle de validation |
|---|---|---|---|
| `node_id` | chaîne | oui | non vide, 64 caractères max. |
| `seq` | entier >= 0 | oui | croissant ; doublon rejeté (V-07) ; une valeur plus petite avec un `ts` plus récent signale un redémarrage |
| `ts` | ISO 8601 avec fuseau | oui | converti en UTC ; pas plus de 5 s dans le futur (V-06) ; strictement croissant (V-08) |
| `water_level_cm` | réel | oui si `sensor_status.water = OK` | sinon peut valoir `null` ; hors [-5 ; 60] cm : valeur écartée (R-12) |
| `rain_mm_h` | réel | non | hors [0 ; 300] : valeur écartée (R-12) |
| `rain_pulses` | entier | non | impulsions depuis la mesure précédente ; hors [0 ; 500] : écartée |
| `sensor_status` | objet | oui | `water` et `rain` valent `OK`, `FAULT` ou `ABSENT` (V-04) |
| `battery_v` | réel | non | informatif |

Les champs inconnus sont ignorés (par exemple `"simulated": true`).

## Sortie : une décision (JSON)

```json
{
  "node_id": "FG-NODE-01", "seq": 105, "ts": "2026-11-15T14:03:50Z",
  "level": 3, "label": "DANGER", "status": "NOMINAL",
  "level_changed": true, "previous_level": 1,
  "reasons": [
    {"rule": "R-01", "text": "Niveau de base N_h=3 (niveau d'eau, référence principale)"},
    {"rule": "R-03", "text": "Niveau d'eau h=22.40 cm >= seuil danger 22 cm"},
    {"rule": "R-04", "text": "Intensité I=41.00 mm/h >= seuil danger 30 mm/h (sans effet)"},
    {"rule": "R-08", "text": "Niveau 3 confirmé : h >= 22 cm sur 2 des 3 dernières mesures (passage immédiat)"}
  ],
  "indicators": {"water_level_smooth_cm": 22.4, "rise_rate_cm_min": null,
                 "rain_intensity_mm_h": 41.0, "rain_1h_mm": 0.539, "rain_3h_mm": 0.539,
                 "rain_24h_mm": 0.539},
  "data_quality": {"water": "OK", "rain": "OK"},
  "technical_alert": false,
  "config_version": "0.1.0", "engine_version": "0.1.0"
}
```

| Champ | Valeurs |
|---|---|
| `level` / `label` | 0 `NORMAL`, 1 `VIGILANCE`, 2 `ALERTE`, 3 `DANGER` (les couleurs sont choisies par D5) |
| `status` | `NOMINAL`, `DEGRADE` (un capteur inexploitable), `DONNEES_INSUFFISANTES` (niveau maintenu), `MESURE_REJETEE` (mesure invalide, état inchangé) |
| `data_quality.*` | `OK`, `FAULT`, `ABSENT` (état déclaré), `OUTLIER` (valeur écartée R-12), `NO_DATA` (pas de donnée) |
| `technical_alert` | `true` si le statut vaut `DEGRADE` ou `DONNEES_INSUFFISANTES` |
| `indicators.*` | `null` si non calculable (capteur inexploitable, historique trop court pour la pente) |

## Codes cités dans `reasons`

| Code | Sens |
|---|---|
| `R-01` ... `R-12` | Règles du TRD §6.3 |
| `H-01` | Hausse en attente de confirmation ou confirmée |
| `H-02` | Baisse en attente, bloquée ou effectuée (un cran) |
| `H-03` | Changement différé par l'anti-oscillation (1 par minute) |
| `V-01` ... `V-08` | Motif de rejet : objet invalide, champ manquant, type, état capteur, horodatage illisible ou sans fuseau, futur, doublon, ordre |
| `INFO` | Information (par exemple redémarrage du nœud détecté) |

## Événement de changement de niveau (FR-12)

`{"node_id", "ts", "previous_level", "new_level", "cause"}` : `cause` liste les codes des règles
à l'origine du changement. Disponible dans `Decision.event` ; exporté dans `out/d5/events_24h.json`.

## Appels côté serveur (D3)

- `RiskEngine.evaluate(mesure, now=None) -> Decision` : à chaque mesure reçue.
- `RiskEngine.tick(node_id, now) -> Decision | None` : à appeler périodiquement (toutes les Ts).
  Renvoie `DONNEES_INSUFFISANTES` si aucune mesure n'est arrivée depuis plus de 3 × Ts.
- `RiskEngine.replay(historique)` : reconstruit l'état après un redémarrage (FR-16).
