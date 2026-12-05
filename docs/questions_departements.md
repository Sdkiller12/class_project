# Questions de D4 aux autres départements

> À transmettre par le chef de projet (action A9). Chaque réponse débloque une tâche de D4.
> Priorités : **C** = critique, **H** = haute, **M** = moyenne (TRD §2.2).
> Les 5 questions les plus urgentes sont marquées ★.

## D1 - Capteurs

| # | Prio | Question | Pourquoi D4 en a besoin |
|---|---|---|---|
| D1-1 ★ | C | Quel capteur de pluie est retenu : pluviomètre à auget basculeur, module de détection (tout ou rien) ou autre ? Quelle grandeur fournit-il ? | Ce choix détermine si D4 peut calculer une intensité en mm/h (règles R-04 et R-06) ou s'il n'a qu'une détection binaire. |
| D1-2 | C | Si c'est un auget : quel volume par basculement (mm par impulsion) ? | Le cumul P1/P3/P24 et l'intensité en dépendent ; la valeur actuelle de 0,2 mm est une hypothèse. |
| D1-3 ★ | C | Capteur de niveau : modèle, plage de mesure, résolution, précision, temps de réponse ? | Les seuils (8/15/22 cm), la plage physique admissible (R-12) et le niveau de bruit attendu en dépendent. |
| D1-4 | C | Quelle courbe de calibration convertit la valeur brute en hauteur (cm) ? Qui l'applique : l'ESP32 ou le serveur ? | D4 attend des centimètres au-dessus d'un zéro de référence ; il faut savoir où se fait la conversion. |
| D1-5 | H | Comportement en panne de chaque capteur : valeur figée, 0, valeur extrême, absence de réponse ? | Les règles de validation (R-12) et le mode dégradé (R-09, R-10) doivent reconnaître ces cas. |
| D1-6 | M | Pouvez-vous fournir les fiches de test des capteurs (séries brutes à vide et en eau) ? | Elles permettent de régler le bruit du simulateur et la règle anti-pic. |

## D2 - ESP32 et messages

| # | Prio | Question | Pourquoi D4 en a besoin |
|---|---|---|---|
| D2-1 | C | Pouvez-vous valider ou modifier le format JSON proposé (`docs/contrat_interface.md`) : noms, unités, types ? | Le moteur valide chaque champ ; tout écart fait rejeter les mesures. |
| D2-2 ★ | C | Quelle période d'échantillonnage et d'envoi (10 s supposées) ? Les mesures sont-elles envoyées une à une ou par lots ? | La fenêtre de pente (5 min), les confirmations (2 mesures) et le délai de données manquantes (3 × Ts) en dépendent. |
| D2-3 | C | Comment l'horodatage est-il obtenu (NTP, RTC) ? Est-il en UTC ? Le numéro `seq` repart-il à 0 au redémarrage ? | Les doublons, l'ordre et les redémarrages sont détectés avec `ts` et `seq`. Une horloge fausse ferait rejeter les mesures (« horodatage dans le futur »). |
| D2-4 | H | Quels codes d'état ou d'erreur de lecture pouvez-vous fournir par capteur (`OK`, `FAULT`, `ABSENT`) ? | Le mode dégradé repose sur ces indicateurs. |
| D2-5 | H | Faut-il exécuter aussi les règles sur l'ESP32 (option hybride C) pour garder la sirène locale si le réseau tombe ? Quelle mémoire et quel CPU sont disponibles ? | Cela décide du portage en C++ ; les golden files sont déjà prêts pour vérifier la parité. |
| D2-6 | M | La tension de batterie sera-t-elle transmise ? | Elle est informative pour D4, mais utile pour diagnostiquer une panne. |

## D3 - Réseau, serveur, base de données

| # | Prio | Question | Pourquoi D4 en a besoin |
|---|---|---|---|
| D3-1 ★ | H | Comment D3 appellera-t-il D4 : import de la bibliothèque Python (`RiskEngine.evaluate`) ou service HTTP (`POST /v1/evaluate`) ? Qui héberge le moteur ? | D4 ne développera le service HTTP (FR-13) que s'il est nécessaire. |
| D3-2 | H | Pouvez-vous créer les tables `risk_decisions`, `risk_events` et `risk_state` proposées (TRD §7) ? | L'audit des décisions et la reconstruction de l'état après redémarrage l'exigent. |
| D3-3 | H | Pouvez-vous fournir les N dernières mesures (24 h) d'un nœud au démarrage du service ? | Le moteur a un état (fenêtres, niveau). Il le reconstruit en rejouant l'historique (`RiskEngine.replay`). |
| D3-4 | H | Comment D3 gère-t-il les mesures en doublon, en retard ou manquantes ? Appellera-t-il `tick()` régulièrement quand aucune mesure n'arrive ? | Sans appel périodique, D4 ne peut pas signaler « aucune mesure depuis 30 s » (R-11). |
| D3-5 | M | Quel protocole (HTTP, MQTT) et quelle latence attendue ? | AC-03 impose la détection du Danger en moins d'1 min ; la latence réseau s'y ajoute. |
| D3-6 | M | Quel mécanisme d'authentification (jeton) vers le service D4 ? | Exigence NFR-08 ; aucun secret ne doit être dans le dépôt. |

## D5 - Tableau de bord

| # | Prio | Question | Pourquoi D4 en a besoin |
|---|---|---|---|
| D5-1 | M | Les champs du contrat de sortie vous suffisent-ils (niveau, libellé, statut, raisons, indicateurs, horodatage) ? Manque-t-il quelque chose ? | Fixer le contrat maintenant évite des remaniements ; un jeu de 24 h simulées est disponible dans `out/d5/`. |
| D5-2 | M | Quelle fréquence de rafraîchissement ? | Elle détermine si D5 consomme chaque décision ou seulement les événements de changement. |
| D5-3 | M | Avez-vous besoin de l'historique des niveaux et des événements de changement ? | Si oui, D3 doit stocker `risk_events` (le format est déjà prêt). |

## D6 - Alertes (sirène, voyants)

| # | Prio | Question | Pourquoi D4 en a besoin |
|---|---|---|---|
| D6-1 ★ | H | Validez-vous la correspondance niveau → action de `docs/niveaux_de_risque.md` (sirène au niveau 3 seulement ?) ? | D4 fournit les conditions de déclenchement ; D6 décide de la réponse matérielle. |
| D6-2 | H | Quel délai maximal acceptez-vous entre un changement de niveau et l'alerte ? | Il doit rester compatible avec la confirmation sur 2 mesures et avec AC-03. |
| D6-3 | H | Quelles règles d'acquittement et de coupure de la sirène ? | D4 garantit au plus un changement par minute ; D6 doit éviter une sirène qui s'active et se coupe en boucle. |
| D6-4 | M | Quelles contraintes d'énergie si le calcul tourne sur l'ESP32 ? | Elles conditionnent la période d'échantillonnage et l'exécution locale. |

## D7 - Maquette et essais

| # | Prio | Question | Pourquoi D4 en a besoin |
|---|---|---|---|
| D7-1 | C | Où est placé le capteur de niveau et quelle est la hauteur de référence (zéro) ? | Les seuils de niveau d'eau sont relatifs à ce zéro. |
| D7-2 | C | Quelle est la hauteur maximale (utile) de la cuve ou du bac d'essai ? | Les seuils provisoires supposent 30 cm utiles ; ils seront mis à l'échelle. |
| D7-3 | M | Quel dispositif permet de simuler la pluie et la montée d'eau (débit réglable) ? | D4 doit reproduire les scénarios S04, S05, S09 et S10 sur la maquette. |
| D7-4 | M | Quels créneaux sont disponibles pour les essais d'intégration ? | Ils sont nécessaires pour planifier la calibration des seuils (jalon M4). |

## Chef de projet

| # | Prio | Question | Pourquoi D4 en a besoin |
|---|---|---|---|
| CP-1 | H | Validez-vous (avec l'encadreur) la définition des 4 niveaux ? | Il faut une seule définition des niveaux dans tout le système. |
| CP-2 | M | Quelles conventions communes adopter (UTC, unités SI, nommage `snake_case`) ? | Elles évitent les erreurs de conversion entre départements. |
| CP-3 | M | Quelle est la date de la première intégration ? | Elle sert à planifier les jalons M3 à M5. |
