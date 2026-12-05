# Journal de recette progressive — Codespaces et K3s

- **Projet :** La Petite Maison de l'Épouvante
- **Dépôt :** `ramsses-tining/petite-maison-epouvante`
- **Branche de suivi :** `docs/recette-journal-codespaces-k3s`
- **Branche de référence :** `develop`
- **Date de la première campagne :** 5 décembre 2026
- **Périmètre :** recette manuelle du prototype dans GitHub Codespaces, Docker et le cluster K3d/K3s local.
- **Règle de conservation :** ce document est complété au fil des retours de test. Il ne remplace pas le runbook procédural `docs/31-recette-complete-codespaces-k3s.md`.

> Les heures techniques recopiées depuis les journaux des conteneurs sont en UTC. Les heures affichées par la boutique sont celles du navigateur (Europe/Paris). Aucune valeur de mot de passe, aucun jeton et aucun secret ne doivent être copiés dans ce journal.

## 1. Objectif et méthode

Cette recette vérifie progressivement le parcours client, les stocks, les commandes, l'authentification, les événements asynchrones Kafka et la supervision. On distingue systématiquement :
- les contrôles effectivement exécutés et leurs preuves ;
- les anomalies rencontrées et leur diagnostic ;
- les contrôles restant à effectuer.

Les commandes de lecture seule sont privilégiées. Les actions modifiant les données (commande, stock, message Kafka de test) sont annoncées avant exécution. Le cluster, ses PVC et les données de démonstration doivent être conservés. Ne pas exécuter `k3d cluster delete`, `docker compose down -v`, de suppression de PVC, ni relancer aveuglément le script complet après modification des stocks.

## 2. Environnement constaté

### 2.1 Outils et cluster

| Élément | Valeur observée |
|---|---|
| Environnement | GitHub Codespaces, Linux |
| Python | 3.12.16 |
| Docker Engine | 29.10.1-1 |
| Docker Compose | v2.40.3 |
| kubectl installé par le script | v1.32.13 |
| k3d | v5.9.0 |
| Cluster | `pme-demo` |
| Contexte kubectl | `k3d-pme-demo` |
| Nœud | `k3d-pme-demo-server-0`, Ready |
| K3s | v1.32.13+k3s1 |
| Topologie | un serveur, aucun agent |
| PostgreSQL / Kafka | instances uniques dans ce laboratoire |

Ce laboratoire est une démonstration locale à un seul nœud. Il ne constitue pas un déploiement HA ou une plateforme de production.

### 2.2 Services et stockage

Au contrôle de l'étape 4 :
- les Deployments API, frontend, Grafana, Kafka-related workers, PostgreSQL exporter et Prometheus étaient prêts (1/1) ;
- les StatefulSets PostgreSQL, Keycloak et Kafka étaient prêts (1/1) ;
- les cinq Jobs d'initialisation/migration observés étaient terminés ;
- les PVC PostgreSQL (2 Gi), Kafka (1 Gi) et Keycloak (512 Mi) étaient tous `Bound`, StorageClass `local-path`, accès `ReadWriteOnce` ;
- les Services observés étaient en ClusterIP, sans Ingress ni LoadBalancer.

Le consommateur d'audit avait deux redémarrages au relevé initial ; voir l'analyse des démarrages en section 7.

### 2.3 Accès web ouverts

Les cinq URL générées par `scripts/k8s-demo.sh` ont été déclarées accessibles par l'utilisateur :
- Boutique : port 5173 ;
- Keycloak : port 8081 ;
- API : port 8000 ;
- Grafana : port 3000 ;
- Prometheus : port 9090.

**Attention :** l'accessibilité des URL n'est pas équivalente à une vérification graphique complète. Les interfaces Web Prometheus et Grafana, ainsi que la console d'administration Keycloak, restent à parcourir dans les étapes dédiées. L'utilisateur n'a pas encore effectué ces connexions/visites dans cette campagne. La connexion OIDC du compte client à la boutique, elle, a bien été validée.

## 3. Journal chronologique des contrôles

### Étape 0 — synchronisation Git

<badge>Validée</badge>

- Dépôt initial propre sur `main`.
- Bascule sur `develop`, puis `git pull --ff-only origin develop`.
- Branche locale alignée sur `origin/develop`.
- Commit de référence constaté : `127d0a3a117e2188de440506c7242a98914f2636`, fusion de la PR #123 qui apporte le runbook de recette.

### Étape 1 — prérequis locaux

<badge>Validée</badge>

Les commandes de diagnostic ont confirmé Linux, Python 3.12.16, curl, sha256sum, Docker Engine et Docker Compose disponibles. `bash scripts/k8s-demo.sh help` répond correctement.

### Étape 2 — état initial et ports

<badge>Partiellement validée</badge>

- `docker ps` ne montrait aucun conteneur actif avant le lancement du laboratoire.
- Les ports 5173, 8081, 8000, 3000 et 9090 étaient libres.
- `docker compose --profile observability ps` n'a pas pu afficher l'état Compose : interpolation bloquée par la variable `POSTGRES_PASSWORD` absente dans `.env`.
- Aucun service Compose n'a été lancé et aucun fichier `.env` n'a été modifié. C'est distinct du déploiement K3s, qui a ensuite démarré avec les secrets générés par le script de bootstrap.

### Étape 3 — lancement du laboratoire K3s

<badge>Validée</badge>

`bash scripts/k8s-demo.sh` s'est terminé avec succès :
- cluster `pme-demo` créé et contexte `k3d-pme-demo` configuré ;
- namespace, Secret et ConfigMaps créés ;
- PostgreSQL, Keycloak et Kafka démarrés ;
- migrations, configuration Keycloak, comptes de démonstration, initialisation Kafka et initialisation exporter exécutées ;
- API, frontend, relais Outbox, consommateur d'audit, Prometheus et Grafana déployés ;
- les vérifications automatiques finales ont réussi : PostgreSQL joignable, OIDC HTTP 200, catalogue (3 produits), magasins Paris/Lyon, stock initial vérifié pour `PME-DEMO-001` à Paris (8), quatre cibles Prometheus UP.

**Précaution importante :** le script comporte une assertion sur le stock de démonstration `PME-DEMO-001` à Paris égal à 8. Le seed ne réinitialise pas nécessairement les stocks modifiés après les tests. Après les commandes ou ajustements de stock, ne pas relancer le script complet sans vérifier/adapter ce contrôle. `bash scripts/k8s-demo.sh status` est le contrôle non destructif à privilégier.

### Étape 4 — ressources Kubernetes

<badge>Validée</badge>

- Nœud Ready.
- Deployments attendus 1/1.
- StatefulSets PostgreSQL, Keycloak et Kafka 1/1.
- Cinq Jobs observés en état Complete.
- PVC PostgreSQL, Kafka et Keycloak tous Bound.
- Services internes ClusterIP.

Le consommateur d'audit affichait deux redémarrages au moment du contrôle ; le Pod était néanmoins Running 1/1.

### Étape 5 — santé HTTP et OIDC

<badge>Validée</badge>

Contrôles exécutés :
- API `/health` : `status=ok`.
- API `/ready` : `status=ok`, base `ok`.
- Découverte OIDC du realm `pme` : réponse valide et issuer public Keycloak.
- Grafana `/api/health` : base de données disponible.
- Prometheus `/-/ready` : prêt.
- Frontend : HTTP 200.

### Étape 6 — accès navigateur

<badge>Partiellement validée</badge>

- L'utilisateur a confirmé que les cinq URL publiées étaient accessibles et que la boutique affichait le catalogue.
- Une URL de test OIDC a d'abord échoué avec `Invalid parameter: redirect_uri`, car le paramètre de suivi `utm_source=chatgpt.com` avait été ajouté à la valeur de `redirect_uri`. L'ouverture de l'adresse publique propre, sans ce paramètre ajouté, a permis d'accéder à la boutique.
- Le compte client a ensuite pu se connecter avec Keycloak (voir étape 7).
- Le réglage de visibilité Private des ports Codespaces reste à confirmer explicitement.
- La visite de la console d'administration Keycloak, de l'interface Prometheus et de Grafana reste à effectuer plus tard ; aucune conclusion de recette visuelle n'est tirée de simples réponses HTTP/API.

### Étape 7 — parcours client et commande

<badge>Validée pour le parcours nominal testé</badge>

Connexion :
- compte : `client-demo` ;
- realm : `pme` ;
- rôle métier observé : `customer` ;
- la zone client « Mes commandes » était accessible ;
- aucun accès d'administration n'était affiché pour ce compte.

Commande manuelle du 5 décembre 2026 :
- magasin : Boutique Lyon Centre ;
- `PME-DEMO-002 — La Nuit des corbeaux` : 2 × 14,50 € = 29,00 € ;
- `PME-DEMO-001 — Le Grimoire des ombres` : 3 × 19,90 € = 59,70 € ;
- total : 5 articles, 88,70 € ;
- identifiant de commande : `21800153-e192-4002-b1f9-b3d5c0944210` ;
- statut : « En attente de paiement » ;
- aucun paiement bancaire réel ;
- le panier a été vidé après validation ;
- la commande apparaît dans « Mes commandes » du compte `client-demo` ;
- les deux produits précédemment disponibles à Lyon étaient affichés épuisés après la commande.

La décrémentation du stock est cohérente avec les quantités commandées. Aucun second clic de confirmation n'a été nécessaire.

### Étape 8 — parcours administrateur

<badge>À faire</badge>

À effectuer avec le compte de démonstration `admin-demo` :
- vérifier le rôle `admin` ;
- accéder à l'interface d'administration ;
- créer un SKU de test unique ;
- contrôler l'ajout de stock et le journal des mouvements (acteur, motif, delta, avant/après) ;
- modifier une donnée du produit ;
- désactiver le produit et vérifier qu'il n'est plus commandable ;
- terminer en laissant le produit de test désactivé, sans suppression physique.

Le test du rôle client seul ne valide pas les autorisations administrateur.

### Étape 9 — flux Kafka / Transactional Outbox

<badge>Validée pour publication, consommation et idempotence nominales</badge>

#### 9.1 Événement de la commande client

Identifiant d'événement :
`e2b75b7e-17db-4545-ab74-0532a82a087e`

Résultats des logs :
- le relais a publié **1 événement** dans `orders.created.v1` ;
- le consommateur a écrit `Événement de commande audité` pour ce même `event_id`.

Contrôle direct PostgreSQL, via les modèles de l'application :
- ligne présente dans `outbox_events` ;
- `event_type=order.created` ;
- `published_at=2026-12-05 06:42:09.094405+00:00` ;
- `attempts=1` ;
- `last_error` vide ;
- ligne présente dans `order_event_audit` ;
- `consumed_at=2026-12-05 06:42:09.221336+00:00`.

L'audit a été persisté environ 127 ms après la publication observée. La chaîne commande → Outbox PostgreSQL → Kafka → consommateur → audit PostgreSQL est donc prouvée pour cette commande.

#### 9.2 Test de déduplication

Le même événement a été republié manuellement deux fois dans `orders.created.v1`, avec son `event_id` d'origine. Le consommateur a écrit deux fois :
`Événement déjà traité event_id=e2b75b7e-17db-4545-ab74-0532a82a087e`.

Vérification en base :
- `AUDIT_ROWS_FOR_EVENT: 1`.

Vérification Prometheus :
- `pme_order_events_duplicated_total = 2`.

**Résultat :** deux doublons détectés, une seule ligne d'audit. Le consommateur idempotent fonctionne sur ce scénario.

#### 9.3 Test Dead Letter Queue

Un message volontairement invalide (JSON UTF-8 incomplet) a été envoyé avec une clé de test unique dans `orders.created.v1`.

Résultats :
- topic DLQ accessible, 3 partitions assignées ;
- message envoyé sur le topic principal ;
- message retrouvé dans `orders.created.dlq.v1` ;
- header `x-source-topic=orders.created.v1` ;
- motif : `Le message n'est pas un document JSON UTF-8 valide.`.

La métrique semblait initialement rester à 0 dans la première requête Prometheus, immédiatement après l'envoi. Le contrôle complémentaire a établi :
- exporter direct du consommateur : `pme_order_events_dead_lettered_total 1.0` ;
- après le scrape suivant (intervalle Prometheus configuré à 15 s), Prometheus : `pme_order_events_dead_lettered_total = 1`.

**Résultat :** routage DLQ et métrique Prometheus validés. Le délai était cohérent avec l'intervalle de scrape ; pas d'anomalie persistante détectée.

#### 9.4 Incidents de démarrage à conserver

Les journaux initiaux ont mis en évidence deux courses au démarrage :
1. À 06:11:26 UTC, le relais a essayé de lire `outbox_events` avant que la table ne soit disponible ; PostgreSQL a répondu `UndefinedTable`. Le relais a ensuite continué à tourner et l'événement de la commande a été publié plus tard. Au moment du vrai événement, `attempts=1` et aucune erreur n'était enregistrée.
2. Une ancienne instance du consommateur, à 06:11 UTC, n'a pas pu joindre Kafka pendant le démarrage (`ECONNREFUSED` répété, puis `KafkaTimeoutError`). Une instance ultérieure a rejoint le consumer group et a traité la commande. Le Pod avait deux redémarrages lors du premier relevé ; les logs `--previous` expliquent au moins une instance arrêtée, pas nécessairement les deux.

Ces événements ne remettent pas en cause le traitement nominal observé, mais montrent que l'ordre de démarrage et le comportement de reprise méritent une vérification et éventuellement une amélioration. Ne pas masquer ces incidents dans le rapport final.

### Étape 10 — Prometheus

<badge>Partiellement validée par API/exporter</badge>

Déjà contrôlé :
- Prometheus est prêt ;
- les quatre cibles attendues étaient UP au lancement ;
- l'API Prometheus confirme `pme_order_events_duplicated_total=2` ;
- l'exporter du consommateur confirme `pme_order_events_dead_lettered_total=1` ;
- Prometheus confirme ensuite cette dernière valeur à 1 après le scrape suivant ;
- `scrape_interval=15s` dans la configuration K3s.

À faire dans l'interface Web :
- ouvrir la page Targets et vérifier les cibles attendues ;
- ouvrir Alerts et contrôler les règles chargées ;
- consulter les métriques Kafka processed/duplicated/retried/dead-lettered/lag ;
- prendre note de toute cible DOWN ou d'une alerte inattendue.

### Étape 11 — Grafana

<badge>En cours — correction appliquée, vérifications finales restantes</badge>

À faire dans l'interface Web avec le compte technique Grafana :
- se connecter ;
- vérifier la source Prometheus ;
- ouvrir le tableau de bord PME ;
- contrôler les panneaux santé des services, PostgreSQL, HTTP et Kafka ;
- observer les panneaux retries, DLQ et consumer lag lorsqu'ils disposent de données.

Aucun canal de notification externe e-mail/Slack n'est attendu dans ce laboratoire.

### Étape 12 — interface 3D, responsive et accessibilité

<badge>À faire</badge>

À tester sur ordinateur et écran mobile :
- page d'accueil et page produit avec rendu 3D ;
- comportement de repli si WebGL indisponible ;
- affichage vers 390 px ;
- préférence de réduction des animations ;
- contrôles clavier et lisibilité.

### Étape 13 — clôture de la recette et préservation

<badge>À faire</badge>

- compléter ce journal avec les preuves et anomalies finales ;
- contrôler une dernière fois l'état des Pods et Services ;
- utiliser `bash scripts/k8s-demo.sh status` ;
- arrêter proprement les port-forwards et mettre en pause le cluster via `bash scripts/k8s-demo.sh stop` si la session est terminée ;
- ne pas supprimer le cluster, les PVC ou les données persistantes ;
- préparer ensuite une PR documentaire vers `develop` pour revue utilisateur.

## 4. Synthèse d'avancement

| Domaine | État au 5 décembre 2026 |
|---|---|
| Prérequis et lancement K3s | Validés |
| Ressources, PVC et santé HTTP | Validés |
| Accès boutique et OIDC client | Validés |
| Commande client et stock | Validés sur un scénario nominal |
| Droits et parcours administrateur | À faire |
| Outbox → Kafka → audit PostgreSQL | Validé sur la commande test |
| Déduplication | Validée : 2 doublons, 1 ligne d'audit |
| DLQ | Validée : message isolé et métrique à 1 |
| Prometheus API / exporter | Validés pour les métriques testées |
| Interface Prometheus | À faire |
| Interface Grafana | HTTP 400 Network confirmé via tunnel Codespaces ; sécurisation des cookies et corrélation serveur à faire |
| Console Keycloak Admin | À faire |
| 3D / mobile / accessibilité | À faire |
| Reprise après indisponibilité et retries | À faire |

## 5. Règles pour les prochaines mises à jour

À chaque nouveau retour :
1. consigner la commande ou l'action réellement exécutée ;
2. noter le résultat observé, sans extrapoler ;
3. classer le contrôle Validé / Partiel / À faire / Échec ;
4. ajouter les anomalies, leur impact et les vérifications requises ;
5. mettre à jour la synthèse ;
6. conserver cette branche comme branche de documentation jusqu'à la PR finale.

Aucune modification applicative n'est incluse dans cette branche à ce stade : son objectif est de conserver la trace de la recette manuelle.

## 6. Organisation Git pendant la campagne

- Le Codespace de test reste sur la branche **`develop`** pendant toute la campagne.
- L'utilisateur ne doit pas basculer sur la branche documentaire pour exécuter les tests.
- La branche `docs/recette-journal-codespaces-k3s` est réservée au journal de recette ; ses mises à jour sont effectuées séparément au fil des résultats confirmés.
- La PR documentaire vers `develop` sera créée à la fin de la campagne, lorsque les tests prévus seront couverts et que le journal aura été relu.
- Les commandes de test et les éventuelles modifications applicatives restent sur le flux de travail normal de `develop`. Toute modification de code nécessitant une PR applicative sera traitée séparément selon le processus habituel.

### Étape 10 — vérification graphique Prometheus

<badge>Interface Targets et règles consultées</badge>

L'utilisateur a parcouru l'interface Web Prometheus le 5 décembre 2026 et a transmis le contenu des pages Targets, Rules/Alerts, Status/TSDB, Flags et Alertmanagers.

#### 10.1 Targets

Cinq groupes de cibles ont été affichés, chacun à 1/1 et en état **UP** :
- `fastapi` — `api:8000/metrics`, dernier scrape d'environ 8,2 s, durée 5 ms ;
- `kafka-order-audit-consumer` — `order-audit-consumer:9109/metrics`, dernier scrape d'environ 4,2 s, durée 3 ms ;
- `keycloak` — `keycloak:9000/metrics`, dernier scrape d'environ 8,6 s, durée 9 ms ;
- `postgres` — `postgres-exporter:9187/metrics`, dernier scrape d'environ 6,6 s, durée 56 ms ;
- `prometheus` — `prometheus:9090/metrics`, dernier scrape d'environ 13,2 s, durée 6 ms.

Les cibles sont toutes joignables au moment de la capture. L'interface affiche un intervalle de scrape de 15 secondes et un timeout de 10 secondes.

#### 10.2 Règles d'alerte

La page des règles montre le groupe `pme-service-sante`, chargé depuis `/etc/prometheus/alerts.yml`, avec neuf règles :
- `PmeScrapeTargetDown` ;
- `PmeApiServerErrors` (libellé UI traduit « Erreurs du serveur PmeApi ») ;
- `PmeApiLatencyP95High` ;
- `PmePostgresUnavailable` ;
- `PmeKeycloakHigh` (libellé UI traduit « Échecs de connexion PmeKeycloakHigh ») ;
- `PmeKafkaOrderConsumerDeadLettered` ;
- `PmeKafkaOrderConsumerLagHigh` ;
- `PmeKafkaOrderConsumerRetriesHigh` ;
- `PmePrometheusConfigReloadFailed` (libellé UI traduit « Échec du rechargement de la configuration de PmePrometheus »).

Les neuf règles étaient présentes et affichées `OK` / inactives au moment de la consultation. Cela indique qu'aucune condition d'alerte n'était actuellement active ; cela ne prouve pas qu'une notification a été émise pendant les tests précédents. En particulier, l'événement DLQ avait été créé plusieurs minutes avant la consultation. L'expression de l'alerte regarde une fenêtre de cinq minutes et comporte un `for: 1m` : la page consultée plus tard ne permet donc pas de confirmer rétrospectivement son passage à l'état Pending/Firing.

La métrique DLQ a, elle, été vérifiée séparément à 1 en exporter direct et dans Prometheus après le scrape suivant. Le compteur et le scraping sont validés ; le déclenchement effectif de la règle DLQ au moment de l'événement n'a pas été observé en direct.

#### 10.3 État du serveur, TSDB et Flags

La page de statut indique :
- Prometheus `3.17.0-rc.0` ;
- rechargement de configuration réussi ;
- zéro corruption WAL ;
- rétention annoncée d'une semaine ou 512 Mio ;
- environ 3 445 séries dans le head au moment de la capture.

La page Flags confirme notamment `--web.enable-lifecycle=true`, `--web.enable-admin-api=false`, `--storage.tsdb.retention.time=1w` et `--storage.tsdb.retention.size=512MiB`.

#### 10.4 Alertmanagers

La page Alertmanagers affiche **aucun gestionnaire d'alertes actif** et aucun gestionnaire supprimé. C'est cohérent avec le périmètre documenté du laboratoire : les règles sont visibles et évaluées dans Prometheus, mais aucun canal de notification externe e-mail/Slack/Alertmanager n'est configuré. Aucune notification externe n'est donc attendue.

**Bilan de l'étape 10 :** cibles Prometheus, règles chargées, état courant des règles, pages de statut/flags et absence d'Alertmanager ont été vérifiés dans le navigateur. Le déclenchement réel d'une alerte n'a pas été testé volontairement et reste hors de ce contrôle.

### Étape 11 — première ouverture du dashboard Grafana

<badge>Ouvert, affichage sans données — diagnostic en cours</badge>

Le 5 décembre 2026, l'utilisateur a ouvert le dashboard provisionné `PME - Vue générale`. Tous les panneaux visibles affichent `No data`, notamment :
- Cibles UP ;
- Débit HTTP de l'API ;
- Part des réponses HTTP 5xx ;
- latence API p95/p50/p99 ;
- connexions et état PostgreSQL ;
- état et événements Keycloak ;
- transactions PostgreSQL ;
- alertes actives ;
- état, événements traités, retries, DLQ, lag et doublons Kafka.

Ce résultat est anormal pour les panneaux d'état, car Prometheus montrait les cinq targets UP et les métriques Kafka ont été interrogées avec succès dans Prometheus. Un faible trafic peut expliquer certaines courbes `rate(...[5m])` vides, mais ne suffit pas à expliquer `sum(up)`, `pg_up` ou `up{job="keycloak"}` vides.

#### Première piste de diagnostic (non confirmée)

- Le JSON du dashboard `infra/observability/grafana/dashboards/pme-overview.json` référence explicitement la datasource Prometheus avec l'UID `prometheus` dans les panels.
- La datasource provisionnée dans `deploy/k8s/base/configmap.yaml` porte le nom `Prometheus`, type `prometheus`, URL `http://prometheus:9090`, mais ne déclare pas de champ `uid` explicite.
- Il faut comparer l'UID réellement créé dans Grafana avec l'UID `prometheus` référencé par les panels. Une différence pourrait expliquer le `No data` généralisé.

Aucune modification de configuration n'a été effectuée à ce stade. Ne pas modifier le dashboard depuis l'interface ni redémarrer Grafana avant d'avoir confirmé la datasource et l'erreur exacte.

#### Contrôle à faire dans l'interface Grafana

1. Ouvrir `Connections → Data sources → Prometheus`.
2. Relever l'UID visible dans l'URL de la page ou les informations de la datasource.
3. Utiliser `Save & test` / `Test` si le bouton est disponible et noter le résultat.
4. Si l'UID correspond bien à `prometheus` et que le test réussit, ouvrir `Explore`, choisir cette datasource et exécuter `up`.
5. Si le test échoue, relever le message exact sans exposer de secrets.

En attente de cette vérification avant toute correction. L'utilisateur reste sur `develop` dans Codespaces ; la branche documentaire reste séparée.

#### 11.1 Inspection de la datasource Grafana

L'utilisateur a ouvert `Connections → Data sources → Prometheus`.

Observations de la capture :
- source nommée `Prometheus`, type Prometheus ;
- source déclarée comme provisionnée, donc non modifiable depuis l'interface ;
- URL serveur affichée : `http://prometheus:9090` ;
- authentification : aucune ;
- intervalle de récupération : 15 s.

L'UID réel de la datasource n'est pas visible dans le contenu transmis (la barre d'adresse du navigateur n'est pas incluse). Le bouton `Test` est disponible en bas de page mais son résultat n'a pas encore été communiqué. **La piste d'un UID différent de `prometheus` reste donc une hypothèse non confirmée.**

Aucune modification n'a été faite dans Grafana ou dans les ConfigMaps.

#### 11.2 Diagnostic du dashboard sans données — écart de provisioning identifié

Comparaison des fichiers versionnés sur `develop` :

- `infra/observability/grafana/provisioning/datasources/prometheus.yml` (provisioning Compose) déclare explicitement `uid: prometheus`.
- `deploy/k8s/base/configmap.yaml` (provisioning Grafana du laboratoire K3s) déclare la datasource `Prometheus`, son type et son URL, mais **omet le champ `uid`**.
- `infra/observability/grafana/dashboards/pme-overview.json` référence explicitement le datasource UID `prometheus` dans les 20 panneaux du dashboard.

La documentation officielle Grafana indique que, si un UID n'est pas renseigné dans le provisioning d'une datasource, Grafana en génère un automatiquement : [Grafana — Provisioning](https://grafana.com/docs/grafana/latest/administration/provisioning/).

Le bouton `Test` de la page datasource a répondu :
`Successfully queried the Prometheus API.`
Cela confirme la connectivité datasource → Prometheus, mais ne confirme pas que les panneaux qui demandent le UID `prometheus` utilisent cette datasource. Le lien Grafana proposé après le test contenait `/dashboard/new-with-ds/PBFA97CFB590B2093`, valeur qui semble être l'UID de la datasource générée ; elle doit encore être confirmée par lecture de l'API Grafana.

**Diagnostic :** l'omission du UID dans le ConfigMap K3s est une cause très probable et directement cohérente avec les 20 panneaux `No data`. Le conflit UID réel / UID attendu ne sera déclaré confirmé qu'après lecture de `GET /api/datasources` ou vérification équivalente.

Correction envisagée après confirmation :
- ajouter `uid: prometheus` à la datasource Prometheus dans le bloc `pme-grafana-provisioning` de `deploy/k8s/base/configmap.yaml` ;
- conserver le JSON du dashboard et la configuration Compose, qui utilisent déjà `prometheus` ;
- appliquer la correction via une branche et une PR applicative séparées, sans modifier manuellement une ressource provisionnée depuis l'interface et sans quitter `develop` dans le Codespace de recette.

#### 11.3 Erreur JavaScript de Metrics Drilldown

Après le test réussi de la datasource, Grafana a affiché une erreur navigateur `NotFoundError: Failed to execute 'removeChild' on 'Node'`, puis une erreur `insertBefore`. La trace inclut le chemin de l'application `grafana-metricsdrilldown-app/drilldown`.

Cette erreur est enregistrée comme un incident d'interface distinct. Elle ne contredit pas la réussite de la requête Prometheus et ne suffit pas à expliquer le problème UID du dashboard. L'utilisateur n'a pas encore pu confirmer si l'erreur se reproduit après rechargement ou dans une session de navigateur sans extension injectant une UI. Aucun changement de plugin ou de configuration n'a été appliqué.

#### 11.4 UID réel confirmé et correction applicative proposée

Le contrôle API Grafana effectué depuis le Codespace a confirmé la datasource :
- `NAME: Prometheus` ;
- `UID: PBFA97CFB590B2093` ;
- `TYPE: prometheus` ;
- `URL: http://prometheus:9090` ;
- `DEFAULT: True`.

Le décalage d'UID est donc **confirmé**, et non plus seulement supposé : les panneaux du dashboard référencent `prometheus`, tandis que la datasource existante utilise `PBFA97CFB590B2093`.

La documentation Grafana précise qu'un UID non indiqué est généré automatiquement et qu'un UID existant ne peut pas être modifié via l'API de mise à jour. Le mécanisme de provisioning `deleteDatasources` supprime l'entrée existante avant de créer la datasource déclarée.

Une PR corrective séparée a été ouverte :
- **PR #125** : [fix: stabiliser l'UID de la datasource Prometheus sous K3s](https://github.com/ramsses-tining/petite-maison-epouvante/pull/125) ;
- branche : `fix/grafana-prometheus-datasource-uid` ;
- fichiers modifiés : `deploy/k8s/base/configmap.yaml` et `backend/tests/unit/test_k8s_bootstrap_guard.py` ;
- correction : `deleteDatasources` pour `Prometheus`, puis datasource recréée avec `uid: prometheus` ;
- test de non-régression : UID du provisioning K3s égal à l'UID référencé par les panneaux du dashboard.

La première exécution de CI sur la PR a détecté un défaut de formatage dans le nouveau test (lignes vides autour de la fonction). Le formatage a été corrigé dans le commit `b461c5903d4e3b472a419a7e0044d3df2a40a510`. Sur ce dernier SHA, la validation Kustomize est de nouveau réussie ; les autres jobs CI, Security et K3d runtime sont encore en cours au moment de cette mise à jour.

**Aucun changement n'a été appliqué au cluster K3s de recette.** L'ancienne datasource continue donc d'être utilisée jusqu'à validation et fusion de la PR, puis déploiement ciblé de la ConfigMap et redémarrage du seul Deployment Grafana. Le Codespace de recette reste sur `develop`.

#### 11.5 Correction de l'UID Grafana fusionnée

La PR corrective **#125** a été fusionnée dans `develop` le 5 décembre 2026.
- Commit de fusion sur `develop` : `6510f800319d39bfffaa4b380b2aa92f2fba3f82`.
- Le fichier `deploy/k8s/base/configmap.yaml` contient désormais `deleteDatasources` pour l'ancienne datasource `Prometheus`, puis la recréation avec `uid: prometheus`.
- Le test de non-régression correspondant a été ajouté dans `backend/tests/unit/test_k8s_bootstrap_guard.py`.

**État au moment de cette entrée :** l'application manuelle au cluster restait à effectuer. Elle a depuis été réalisée et ses résultats sont détaillés en section 11.6. Le Codespace est resté sur `develop` ; seule la ConfigMap `pme-grafana-provisioning` a été actualisée, puis seul le Deployment Grafana a été redémarré.

Contrôles GitHub Actions consultés après la fusion sur le commit `6510f800319d39bfffaa4b380b2aa92f2fba3f82` :
- succès : Build et test du Dev Container ;
- succès : Qualité et tests de l'API ;
- succès : Validation Kustomize ;
- succès : Sécurité des workflows ;
- succès : CodeQL Python ;
- succès : Gitleaks ;
- encore en cours au dernier relevé : Build/migrations/intégration, Trivy, attente CI/Security sur le même SHA et runtime K3d.

L'application de la ConfigMap au cluster de recette est donc une étape manuelle distincte, qui reste à faire après synchronisation sûre du Codespace sur le commit fusionné.

#### 11.6 Synchronisation et application ciblée de la correction dans K3s

Le 5 décembre 2026, après fusion de la PR #125, l'utilisateur a synchronisé son Codespace en restant sur la branche `develop`.

**Synchronisation Git :**
- `git fetch origin` puis `git pull --ff-only origin develop` ont réussi en fast-forward ;
- HEAD local et `origin/develop` correspondent au commit de fusion `6510f80` (`6510f800319d39bfffaa4b380b2aa92f2fba3f82`) ;
- `.local/` apparaissait comme non suivi dans `git status` ; il a été conservé localement et n'a été ni ajouté à Git ni supprimé.

**État initial de la ressource K3s :**
- le ConfigMap `pme-grafana-provisioning` existait dans le namespace `pme-demo` ;
- son ancienne valeur `datasource.yaml` ne contenait ni `deleteDatasources`, ni UID explicite ;
- le dashboard, lui, attendait l'UID `prometheus`.

**Validation puis application ciblée :**
- un script Python a extrait exactement le document YAML nommé `pme-grafana-provisioning` depuis `deploy/k8s/base/configmap.yaml` ;
- `kubectl apply --dry-run=server -f -` a répondu `configmap/pme-grafana-provisioning configured (server dry run)` ;
- l'application réelle du même document ciblé a répondu `configmap/pme-grafana-provisioning configured` ;
- la lecture immédiate du ConfigMap via JSONPath a confirmé `deleteDatasources` pour `Prometheus`, `orgId: 1`, puis `uid: prometheus`, `type: prometheus`, `access: proxy`, URL `http://prometheus:9090`, `isDefault: true` et `editable: false`.

La sélection du document unique a évité de réappliquer les autres ConfigMaps ou l'ensemble des ressources Kustomize.

**Redémarrage contrôlé de Grafana :**
- commande exécutée : `kubectl --context k3d-pme-demo -n pme-demo rollout restart deployment/grafana` ;
- résultat : `deployment.apps/grafana restarted` ;
- attente de déploiement : `kubectl ... rollout status deployment/grafana --timeout=180s` ;
- résultat final : `deployment "grafana" successfully rolled out`.

Le redémarrage du seul Deployment Grafana est donc confirmé. Aucune commande de redémarrage de PostgreSQL, Kafka, Keycloak, API, frontend, Prometheus ou des autres services n'a été exécutée dans cette séquence. Aucun PVC, aucune commande client et aucun stock n'ont été modifiés par ces opérations.

**Contrôle API Grafana après rétablissement de l'accès local :**
- endpoint interrogé : `GET http://127.0.0.1:3000/api/datasources` ;
- authentification Basic lue depuis `.local/k8s-demo-secrets.env` ; aucun mot de passe n'a été affiché ;
- datasource retournée :
  - nom : `Prometheus` ;
  - UID : `prometheus` ;
  - type : `prometheus` ;
  - URL : `http://prometheus:9090` ;
  - `isDefault: true`.

**Résultat :** l'UID réel provisionné après le redémarrage correspond exactement à l'UID attendu par les panneaux du dashboard. Le contrôle de configuration via l'API Grafana est validé. La vérification visuelle du dashboard (présence de données et comportement des 20 panneaux) reste à réaliser ; ne pas déclarer la recette Grafana complètement terminée avant ce contrôle.

**État de validation à ce stade :**
- le nouveau contenu du ConfigMap est confirmé dans Kubernetes ;
- le redémarrage contrôlé de Grafana est réussi ;
- l'UID réellement provisionné après redémarrage a été relu via l'API Grafana et vaut `prometheus` (contrôle réussi) ;
- le dashboard `PME - Vue générale` doit encore être rechargé dans le navigateur et ses panneaux vérifiés.

La correction de configuration est appliquée, mais le rétablissement des panneaux ne doit pas être déclaré validé tant que l'API Grafana et l'affichage du dashboard n'ont pas été contrôlés.

**Tentative de lecture de l'API Grafana après redémarrage :**
- un script Python local a tenté d'interroger `http://127.0.0.1:3000/api/datasources`, en lisant les identifiants depuis `.local/k8s-demo-secrets.env` sans afficher le mot de passe ;
- la requête a échoué avec `[Errno 111] Connection refused` ;
- ce résultat indique que l'adresse locale `127.0.0.1:3000` n'acceptait pas de connexion à cet instant. Il ne prouve pas, à lui seul, que le Pod Grafana est en échec : l'état du port-forward local et du service doit d'abord être vérifié ;
- aucun secret n'a été communiqué, et aucune nouvelle modification du cluster n'a été effectuée pendant cette tentative.

**Diagnostic du refus de connexion : contrôles effectués**
- Deployment `grafana` : `1/1` READY, `1` UP-TO-DATE, `1` AVAILABLE ;
- Pod courant `grafana-6cbf5f5575-mhzks` : `1/1 Running`, zéro redémarrage, âge observé environ 5 min 32 s ;
- Service `grafana` : présent, type `ClusterIP`, port `3000/TCP` ;
- aucun processus n'écoutait sur le port local 3000 au moment du contrôle ;
- aucun processus port-forward Grafana actif n'a été retrouvé à partir du fichier PID ;
- les dernières lignes du journal montrent plusieurs connexions réussies, puis à 08:11:51 UTC l'erreur `network namespace ... is closed`, suivie de `lost connection to pod`.

**Conclusion étayée :** Grafana et son Service Kubernetes sont sains au moment du relevé. Le port-forward précédent s'est arrêté lorsque l'ancien Pod ciblé a été remplacé pendant le rollout. Le refus sur `127.0.0.1:3000` est donc expliqué par l'absence de tunnel local, et non par un échec constaté du Deployment Grafana.

**Résultat du contrôle local effectué ensuite :**
- une nouvelle tentative de lancement manuel du port-forward a échoué avec `bind: address already in use` sur `0.0.0.0:3000` ;
- immédiatement après, `curl -i --max-time 10 http://127.0.0.1:3000/api/health` a répondu `HTTP/1.1 200 OK` ;
- corps de réponse : `database=ok`, Grafana `13.3.2`, commit `bd754986872f554d30a147ebd605a7fe15881a28`.

**Interprétation :** le port local 3000 est déjà occupé par un listener qui route effectivement vers Grafana. Il ne faut pas démarrer un second port-forward sur ce port. L'endpoint de santé est fonctionnel et la vérification API datasource peut reprendre directement sur `127.0.0.1:3000`. La source exacte du listener existant n'est pas encore identifiée ; ce n'est pas bloquant pour la suite tant que le health check reste à 200.

**Action suivante :** interroger `http://127.0.0.1:3000/api/datasources` avec l'identité technique Grafana, puis vérifier l'UID réel. Ne pas lancer un deuxième port-forward, ne pas redémarrer de Pod et ne pas relancer `scripts/k8s-demo.sh`.

**Incident lors de la tentative de relance en arrière-plan :**
- l'utilisateur indique que le processus s'arrête et que le terminal se ferme lors de l'exécution du bloc proposé ;
- le bloc contenait des sorties explicites `exit 1` dans les chemins d'erreur. Si le test de santé échoue ou si le port-forward s'arrête, ces sorties terminent le shell interactif dans lequel le bloc est collé ;
- cette structure de commande est inadaptée à une exécution interactive. La cause exacte de l'échec du port-forward n'est pas encore confirmée ;
- méthode de reprise retenue : lancer `kubectl port-forward` au premier plan dans un terminal dédié (le terminal doit rester occupé tant que le tunnel fonctionne), puis effectuer les tests depuis un second terminal. Aucun redémarrage de service n'est nécessaire.

**Retour visuel Grafana après le contrôle API (5 décembre 2026) :**
- page datasource Prometheus : le bandeau `Successfully queried the Prometheus API.` est visible ; URL `http://prometheus:9090`, scrape interval affiché 15 s ;
- page Metrics Drilldown : source Prometheus sélectionnée et catalogue de 912 métriques affiché ;
- dashboard `PME - Vue générale`, période `Last 1 hour` : les 20 panneaux affichent encore `No data`, y compris `Cibles UP`, `État PostgreSQL`, `État Keycloak`, `Alertes actives` et les panneaux Kafka.

**Interprétation :** l'UID est confirmé correct et Grafana peut joindre l'API Prometheus / découvrir les noms de métriques. La correction UID a donc résolu le problème de datasource, mais pas le problème d'exécution ou de résultat des requêtes du dashboard. L'hypothèse d'un simple manque de trafic ne peut pas expliquer les panneaux d'état tels que `sum(up)`, `pg_up` ou `up{job="keycloak"}`.

**Diagnostic suivant :** interroger directement l'API HTTP de Prometheus pour quelques expressions de base (`sum(up)`, `pg_up{job="postgres"}`, `up{job="keycloak"}`, `up{job="kafka-order-audit-consumer"}`). Ces résultats permettront de séparer un problème de données Prometheus d'un problème de requêtes/configuration du dashboard Grafana. Aucune modification du dashboard ni des services n'a été effectuée pendant ce contrôle visuel.

**Résultats des requêtes Prometheus directes (5 décembre 2026) :**
Les quatre requêtes ont été exécutées sur `http://127.0.0.1:9090/api/v1/query` et ont toutes répondu avec `status=success` :
- `sum(up)` : une série, valeur `5` ;
- `pg_up{job="postgres"}` : une série, labels `job=postgres`, `instance=postgres-exporter:9187`, valeur `1` ;
- `up{job="keycloak"}` : une série, labels `job=keycloak`, `instance=keycloak:9000`, valeur `1` ;
- `up{job="kafka-order-audit-consumer"}` : une série, labels `job=kafka-order-audit-consumer`, `instance=order-audit-consumer:9109`, valeur `1`.

**Conclusion :** Prometheus renvoie bien les séries attendues pour les quatre requêtes d'état. L'hypothèse d'une absence générale de données ou de cibles de supervision est écartée. Le panneau Grafana `Cibles UP`, dont l'expression versionnée est `sum(up)`, devrait donc pouvoir afficher `5`. Les 20 panneaux encore à `No data` orientent maintenant le diagnostic vers le dashboard effectivement chargé ou le chemin d'exécution des requêtes par Grafana. Aucune donnée ni configuration n'a été modifiée pendant ce contrôle.

**Diagnostic suivant :** lire le dashboard actuellement servi par l'API Grafana (`GET /api/dashboards/uid/pme-overview`) et comparer son contenu aux expressions versionnées. Ensuite, tester une requête Prometheus via l'API datasource Grafana pour distinguer l'exécution Grafana d'un problème de provisionnement/chargement du dashboard.

#### 11.7 Dashboard réellement chargé et exécution instantanée via Grafana

Le 5 décembre 2026, les contrôles suivants ont été exécutés contre l'API Grafana locale, avec le secret technique lu depuis `.local/k8s-demo-secrets.env` sans affichage du mot de passe.

**Dashboard servi par Grafana :**
- endpoint : `GET /api/dashboards/uid/pme-overview` ;
- réponse HTTP : `200` ;
- titre : `PME - Vue générale` ;
- UID : `pme-overview` ;
- version retournée par l'API : `1` ;
- 20 panneaux chargés ;
- les panneaux contrôlés (IDs 1, 6, 7 et 20) utilisent tous la datasource `{type: prometheus, uid: prometheus}` ;
- leurs expressions correspondent au JSON versionné : `sum(up)`, `pg_up{job="postgres"}`, `up{job="keycloak"}`, `up{job="kafka-order-audit-consumer"}`.

**Exécution d'une requête instantanée via la datasource Grafana :**
- endpoint : `POST /api/ds/query` ;
- datasource fournie : Prometheus, UID `prometheus` ;
- expression : `sum(up)` ;
- mode : instantané (`instant=true`) ;
- réponse HTTP globale et résultat de la requête : `200` ;
- une frame numérique retournée, avec valeur `5` ;
- expression exécutée exposée par Grafana : `sum(up)`, type résultat `vector`.

**Conclusion intermédiaire :** Grafana charge bien le dashboard attendu, ses références de datasource et les expressions de santé sont correctes, et son backend sait interroger Prometheus en mode instantané. Le diagnostic n'est donc plus compatible avec une panne générale de datasource ou une absence de données. Le mode temporel des panneaux (requêtes range) doit être comparé au test instantané, car les panneaux Time series utilisent normalement une requête sur un intervalle.

**Étape suivante :** exécuter `sum(up)` et `pg_up{job="postgres"}` via `POST /api/ds/query` en mode range (`instant=false`, `range=true`) sur la même période d'une heure. Noter le statut, le nombre de frames et d'échantillons, les premières/dernières valeurs, et toute erreur retournée. Ne modifier aucun panneau ni ressource Kubernetes avant ce résultat.

#### 11.8 Exécution temporelle Grafana — requêtes de santé

Le 5 décembre 2026, les requêtes temporelles ont été exécutées directement via `POST /api/ds/query` avec la datasource `prometheus`, fenêtre `now-1h` à `now`, `instant=false`, `range=true`, intervalle 15 000 ms et maximum 1 000 points.

Résultats :
- requête `sum(up)` : HTTP global 200, statut de requête 200, aucune erreur, une frame, 241 échantillons ; première valeur 5, dernière valeur 5 ;
- requête `pg_up{job="postgres"}` : HTTP global 200, statut de requête 200, aucune erreur, une frame, 241 échantillons ; première valeur 1, dernière valeur 1 ;
- dernier timestamp observé pour les deux : `1796460645000` ms epoch.

**Conclusion :** Grafana sait également exécuter des requêtes Prometheus temporelles et retourner des séries complètes. Les deux expressions correspondent à celles utilisées dans les panneaux de santé du dashboard. L'hypothèse d'une incompatibilité générale du mode range est écartée. La persistance des 20 panneaux `No data` est donc à investiguer côté rendu du panel, provisioning/version du dashboard ou requêtes exactes émises par le navigateur. Aucune modification du dashboard ou des services n'a été effectuée pendant ce contrôle.

**Diagnostic suivant :** comparer le dashboard servi par Grafana et la définition versionnée/provisionnée dans le dépôt (métadonnées `meta`, version du dashboard, dossier, source fichier, configuration du provider et ConfigMap des dashboards). Si les définitions concordent, utiliser l'Inspecteur de requête d'un panneau dans le navigateur pour relever la requête exacte, sa réponse et toute erreur Grafana/JavaScript associée. Ne pas modifier le dashboard ni appliquer de ConfigMap supplémentaire avant cette comparaison.

#### 11.9 Vérification du provisionnement du dashboard

Après le succès des requêtes instantanées et temporelles via l'API Grafana, le dashboard servi a été comparé aux expressions du dépôt. Les panneaux 1, 6, 7 et 20 utilisent les bons UID et expressions, mais il reste à vérifier que le fichier JSON réellement monté dans le Pod est la même révision que celle du dépôt.

Le code de déploiement montre que :
- le Deployment Grafana monte le ConfigMap `pme-grafana-dashboards` sous `/etc/grafana/dashboards` ;
- le chemin par défaut `/etc/grafana/dashboards/pme-overview.json` est également déclaré dans l'environnement du conteneur ;
- ce ConfigMap est créé séparément par `scripts/bootstrap-k8s-demo.sh` à partir de `infra/observability/grafana/dashboards`, et n'est pas le ConfigMap `pme-grafana-provisioning` corrigé par la PR #125.

Il faut donc contrôler son contenu/version/digest et les métadonnées `meta` du dashboard via l'API Grafana avant toute action. Le ConfigMap dashboard n'a pas été modifié dans cette étape.

**Contrôle complémentaire navigateur à prévoir :** ouvrir l'Inspecteur de requête (Query inspector) du panneau `Cibles UP` ou `État PostgreSQL` et relever la requête réellement envoyée, la réponse, les erreurs et les données de frame. Les requêtes directes via `/api/ds/query` retournant 241 échantillons, ce contrôle permettra de distinguer un problème de requête émise par le frontend d'un problème de rendu des panels. Une anomalie JavaScript Grafana/Metrics Drilldown avait déjà été relevée précédemment ; elle reste une piste séparée, non encore corrélée avec les panneaux.

**Précaution :** ne pas relancer `scripts/k8s-demo.sh` ni réappliquer Kustomize à ce stade. Le bootstrap réappliquerait un ensemble plus large de ressources et relancerait les tâches de démonstration ; la vérification doit rester strictement en lecture seule.

**Découverte sur le montage du dashboard dans le cluster :**
L'inspection du dépôt confirme que le JSON du dashboard ne vient pas du ConfigMap de datasource :
- `deploy/k8s/base/monitoring.yaml` monte séparément `pme-grafana-dashboards` vers `/etc/grafana/dashboards` ;
- le Deployment configure le dashboard par défaut à `/etc/grafana/dashboards/pme-overview.json` ;
- `scripts/bootstrap-k8s-demo.sh` crée ce ConfigMap avec `kubectl create configmap pme-grafana-dashboards --from-file=infra/observability/grafana/dashboards` ;
- le provider dashboard provisionné charge les fichiers depuis `/etc/grafana/dashboards`.

Cette ressource est distincte de `pme-grafana-provisioning`, seul ConfigMap mis à jour pour la correction UID. Il faut donc vérifier en lecture seule que le contenu `pme-overview.json` du ConfigMap installé correspond exactement au fichier du dépôt, puis examiner `meta.provisioned` / `provisionedExternalId` retournés par l'API Grafana. Aucune réapplication du ConfigMap dashboard ni relance du bootstrap n'a été effectuée.

#### 11.10 Intégrité du fichier dashboard et métadonnées de provisioning

Le 5 décembre 2026, comparaison en lecture seule du fichier local du dépôt et du ConfigMap `pme-grafana-dashboards` installé dans Kubernetes :

- SHA-256 du fichier du dépôt : `3822249ace4aa4f07dfa1e951cbb3d83b7e2ee46eeacecb7205fbd2b93d984be` ;
- SHA-256 du fichier installé : `3822249ace4aa4f07dfa1e951cbb3d83b7e2ee46eeacecb7205fbd2b93d984be` ;
- comparaison : `Contenu identique : True` ;
- version JSON : `3` des deux côtés ;
- nombre de panneaux : `20` des deux côtés.

L'API Grafana `GET /api/dashboards/uid/pme-overview` retourne :
- titre : `PME - Vue générale` ;
- UID : `pme-overview` ;
- version exposée par l'API : `1` ;
- 20 panneaux ;
- `meta.provisioned=true` ;
- `meta.provisionedExternalId=pme-overview.json` ;
- dossier : `Petite Maison` ;
- URL : `/d/pme-overview/pme-vue-generale`.

La version retournée dans les métadonnées API est distincte du champ `version: 3` contenu dans le JSON du dashboard ; elle est consignée telle qu'observée et n'est pas considérée seule comme une anomalie.

**Conclusion :** le ConfigMap du dashboard contient exactement le fichier versionné dans le dépôt et Grafana confirme qu'il l'a provisionné depuis `pme-overview.json`. La désynchronisation du JSON, une mauvaise identité de dashboard ou un UID différent ne sont pas confirmés comme causes. Avec les requêtes directes et temporelles API Grafana déjà validées, le diagnostic se concentre désormais sur le chemin frontend navigateur / transformation des DataFrames / rendu des panneaux.

**Contrôle restant :** utiliser l'Inspecteur de requête du panneau `Cibles UP` (ID 1) ou `État PostgreSQL` (ID 6), depuis le dashboard affichant `No data`. Relever l'expression, la requête réellement envoyée, le statut HTTP, l'erreur éventuelle et l'onglet Response/Data. Vérifier si l'inspecteur reçoit la valeur 5/1 ou lui aussi une réponse vide/erreur. Ne pas modifier le JSON ni les ConfigMaps avant d'avoir ce résultat.

#### 11.11 Query Inspector du panneau « Cibles UP » — requête navigateur

L'utilisateur a ouvert l'Inspecteur de requête du panneau 1 (titre affiché par le navigateur : « Câbles UP », correspondant au panneau `Cibles UP`) dans le dashboard Grafana le 5 décembre 2026.

Informations visibles :
- endpoint relatif : `api/ds/query?ds_type=prometheus&requestId=SQR123` ;
- méthode : `POST` ;
- datasource : type `prometheus`, UID `prometheus` ;
- expression : `sum(up)` ;
- `refId=A`, intervalle demandé `intervalMs=15000`, `maxDataPoints=266` ;
- plage `from=1796457363199` à `to=1796460963199` ;
- panneau : ID `1`, type `stat`, calcul `lastNotNull` ;
- statistiques UI : temps total de requête 31 ms, une requête, nombre total de lignes 0 ;
- objet de réponse affiché : champs `message`, `error` et `response` vides ;
- aucune erreur explicite n'est visible dans le résumé transmis.

**Écart constaté :** la même expression `sum(up)`, envoyée à Grafana par le script via `POST /api/ds/query` en mode range sur la même période, avait retourné HTTP 200, une frame et 241 échantillons dont la valeur restait 5. La requête directe Prometheus retournait également 5. Le navigateur indique cependant zéro ligne. La cause n'est pas encore déterminée.

**Contrôle complémentaire demandé :** dans le même Inspecteur de requête :
1. cliquer sur `Refresh` pour forcer la collecte réelle de la requête ;
2. ouvrir l'onglet `Données` et relever les frames/champs/valeurs retournés ;
3. ouvrir `Erreurs et avertissements` et relever tout message ;
4. ouvrir l'onglet `Requête` et vérifier si la requête envoyée comprend un mode instantané ou temporel ainsi que les paramètres de plage.

Ne pas publier de cookies, jetons, en-têtes d'authentification ou identifiants. Aucune modification du dashboard, des ConfigMaps ou des services n'a été effectuée pendant cet examen.

**Complément de l'onglet Données transmis le 5 décembre 2026 :**
- dans Query Inspector → `Données`, l'interface affiche `No data` ;
- le JSON affiché contient `"message": ""`, `"error": ""`, `"response": ""` ;
- aucune frame ni série n'est présentée dans cet onglet ;
- cela confirme que l'inspecteur navigateur ne montre pas de données exploitables, mais ne fournit pas le corps brut de la réponse réseau ni une erreur explicite.

**Contrôle toujours requis :** récupérer le contenu de l'onglet `Erreurs et avertissements` après un `Refresh` dans Query Inspector. À ce stade, ne pas conclure à un défaut Prometheus : les requêtes de même expression fonctionnent via API Grafana instantanée et temporelle. Le diagnostic reste centré sur le retour navigateur / DataFrame / rendu du panel.

**Résultat de l'onglet Erreurs et avertissements transmis le 5 décembre 2026 :**
- Query Inspector du panneau `Cibles UP` affiche `Error` puis `Query error: 400` ;
- le bloc de réponse affiché contient toujours `message`, `error` et `response` vides ;
- ce résultat confirme que la requête déclenchée par l'interface échoue avec HTTP 400, au lieu de renvoyer simplement une série vide ;
- cela explique l'état `No data` des panneaux, mais la cause précise du 400 reste à établir.

**Écart avec les tests API manuels :** les requêtes `sum(up)` instantanée et temporelle envoyées manuellement à `POST /api/ds/query` ont répondu HTTP 200 (valeur 5, puis 241 échantillons), alors que la requête lancée par le panneau en navigateur échoue HTTP 400. Il faut comparer le corps JSON exact envoyé par le navigateur au payload manuel, puis examiner les logs du serveur Grafana au moment du test.

**Contrôles suivants :**
1. Query Inspector → onglet `Requête` puis `JSON` : récupérer le corps de la requête effective et les détails de l'erreur, en masquant tout cookie, jeton, en-tête d'authentification ou identifiant sensible ;
2. logs du Deployment Grafana sur les dernières minutes afin de repérer le message serveur associé au HTTP 400.

Aucun changement de code, de dashboard ou de ressource Kubernetes n'a été appliqué après cette erreur.

**Journaux Grafana corrélés (5 décembre 2026, lecture `--since=15m`) :**
- plusieurs avertissements `search-manifest-watcher` indiquent `source listed zero manifests`, avec conservation du jeu précédent ;
- le plugin Prometheus a journalisé des appels `callResource` avec `status=ok` ;
- un handler `query_data` a été journalisé avec `queryCount=1` ;
- le plugin Prometheus a journalisé une exécution `endpoint=queryData`, datasource `Prometheus`, UID `prometheus`, plugin version `13.3.2`, `status=ok` ;
- plusieurs requêtes GET vers `/apis/quotas.grafana.app/v0alpha1/namespaces/default/usage` ont retourné HTTP `501`, depuis l'interface Grafana, avec des referers de pages dashboards.

**Interprétation prudente :** les lignes fournies ne montrent pas un échec du plugin Prometheus pour l'appel `queryData` journalisé ; celui-ci est marqué `status=ok`. Les réponses HTTP 501 concernent une autre route API Grafana (`quotas.grafana.app`) et ne sont pas démontrées comme la cause du HTTP 400 affiché par le Query Inspector. Les avertissements du manifest watcher ne sont pas non plus établis comme liés aux requêtes Prometheus. La corrélation exacte entre le 400 navigateur et les logs serveur n'est donc pas encore trouvée.

**Contrôle décisif restant :** dans Query Inspector → onglet `Requête` puis `JSON`, récupérer le corps JSON exact transmis par le navigateur (et si affiché, statut/response brut). Masquer les cookies, tokens, headers Authorization et toute donnée d'identification. On comparera ce payload au POST manuel qui retourne 200. Éviter pour l'instant de modifier la configuration, le plugin, le dashboard ou de désactiver des extensions sans preuve.

#### 11.12 Erreur JavaScript Grafana lors de l'ouverture de l'inspecteur / page

Le 5 décembre 2026, au lieu de l'onglet JSON de Query Inspector, l'interface Grafana a affiché une page `Page error` avec l'erreur navigateur :
`NotFoundError: Failed to execute 'insertBefore' on 'Node': The node before which the new node is to be inserted is not a child of this node.`

La trace transmise contient principalement les bundles frontend Grafana :
- `/public/build/69375.40e3294b3bba01ca.js` ;
- `/public/build/18631.ceb2a2734f477243.js` ;
- `/public/build/97417.253edfc081798061.js`.

Le contenu de la page inclut également une interface injectée/overlay « Chat AI / QuestionAI » au-dessus de Grafana. Une erreur de manipulation du DOM par le frontend Grafana, un plugin ou une extension/injection navigateur est plausible, mais la trace fournie ne permet pas encore d'identifier le composant fautif avec certitude. Il n'est pas démontré que cette exception DOM soit la cause serveur du HTTP 400 observé dans Query Inspector.

Cette erreur s'ajoute à la précédente exception DOM `removeChild` / `insertBefore` apparue dans une trace contenant `grafana-metricsdrilldown-app/drilldown`. La répétition renforce la piste d'un problème de rendu frontend ou d'interférence DOM côté navigateur, sans la confirmer.

**Prochaine vérification non destructive :**
1. ouvrir Grafana dans une fenêtre de navigation privée ou dans un profil de navigateur propre, en désactivant les extensions et outils qui injectent une interface dans la page ;
2. se reconnecter à Grafana et ouvrir directement le dashboard `/d/pme-overview/pme-vue-generale` ;
3. vérifier si la page error se reproduit et si le panneau `Cibles UP` affiche toujours `No data` ;
4. si le dashboard fonctionne dans une session propre, isoler l'extension/injection responsable en réactivant les extensions une à une ; si l'erreur se reproduit, conserver la capture et la console navigateur pour diagnostic Grafana/plugin.

Aucun code, dashboard, ConfigMap ou service Kubernetes n'a été modifié à la suite de cette erreur.

#### 11.13 Reproduction en navigation privée — hypothèse extension non confirmée

Le 5 décembre 2026, l'utilisateur a ouvert le dashboard Grafana dans une fenêtre de navigation privée / session sans l'interface QuestionAI visible.

Résultat :
- le dashboard `PME - Vue générale` affiche toujours `No data` sur les panneaux ;
- le Query Inspector reste accessible ;
- une nouvelle requête affiche `api/ds/query?ds_type=prometheus&requestId=SQR143`, méthode `POST`, avec une période d'une heure ;
- les objets `request`, `data` et les éléments de `queries` sont encore repliés dans la capture, de sorte que l'expression et le corps JSON exact ne sont pas visibles ;
- l'objet `response` affiché contient `message`, `error` et `response` vides.

**Conclusion :** le problème persiste dans une session privée. L'hypothèse d'une extension QuestionAI comme cause unique est donc affaiblie et n'est pas retenue comme explication principale. Le Query Inspector ne montre toujours pas le détail exploitable de la requête fautive.

**Contrôle suivant :** dans Query Inspector → onglet `Query`, cliquer sur `Expand all` afin de déplier `request`, `data`, `queries[0]` et `response`. Relever précisément `expr`, `instant`, `range`, `from`, `to`, `intervalMs`, `maxDataPoints`, ainsi que `status`, `error` et le contenu de réponse. Les informations d'authentification/cookies ne doivent pas être partagées. Ensuite, corréler l'heure du refresh avec les logs Grafana afin d'identifier le HTTP 400. Aucune configuration ni ressource n'a été modifiée pendant ce test.

**Relevé détaillé du Query Inspector en navigation privée (5 décembre 2026) :**
Après `Expand all`, le panneau 1 montre :
- URL relative : `api/ds/query?ds_type=prometheus&requestId=SQR121` ;
- méthode : `POST` ;
- requête unique `refId=A` ;
- datasource : `type=prometheus`, `uid=prometheus` ;
- expression : `sum(up)` ;
- légende : `Cibles disponibles` ;
- `intervalMs=15000`, `maxDataPoints=266`, `utcOffsetSec=3600`, `datasourceId=1` ;
- intervalle texte vide ;
- plage `from=1796459893704` (`2026-12-05 08:38:13.704 UTC`) à `to=1796463493704` (`2026-12-05 09:38:13.704 UTC`), soit une heure ;
- champs optionnels affichés `longVector=undefined` et `queryCachingTTL=undefined` ;
- l'objet `response` affiche `message=""`, `error=""`, `response=""`.

Les champs `instant` et `range` ne sont pas présents dans cet objet Query Inspector présenté. Le Query Inspector indique toujours une erreur HTTP 400 lors de l'actualisation. Le corps JSON ne contient pas de détail supplémentaire dans la capture.

**Comparaison :** le test manuel Grafana en mode range utilisait une fenêtre d'une heure, un intervalle 15 secondes et retournait 241 échantillons avec HTTP 200. Le navigateur envoie une seule requête avec les mêmes expression, datasource et ordre de grandeur d'intervalle, mais sa réponse est signalée HTTP 400. La différence de `maxDataPoints` (266 côté navigateur contre 1 000 côté test manuel) n'est pas à elle seule une cause démontrée.

**Diagnostic suivant :** reproduire une seule fois le clic `Refresh` dans Query Inspector, puis lire immédiatement les logs Grafana sur les 2 dernières minutes (sans filtre restrictif dans un premier temps) pour capturer le message qui correspond au nouvel appel. Si le serveur ne journalise pas l'erreur, inspecter dans les outils développeur du navigateur l'onglet Network → requête `api/ds/query` → statut 400 → réponse brute / payload envoyé. Aucun code ni ressource Kubernetes n'a été changé.

**Journaux Grafana immédiatement après le nouveau contrôle (5 décembre 2026) :**
- commande exécutée : `kubectl logs deployment/grafana --since=3m --all-containers=true --timestamps`, puis sortie limitée aux 160 dernières lignes ;
- extrait couvert : environ 09:37:50 UTC à 09:39:44 UTC ;
- plusieurs requêtes GET `/apis/quotas.grafana.app/v0alpha1/namespaces/default/usage` ont retourné HTTP `501` ;
- le log indique aussi `custom route handler succeeded` pour `GET /usage`, suivi d'un statut global 501 dans `Request Completed` ;
- avertissements périodiques `search-manifest-watcher: source listed zero manifests` ;
- connexions `/api/live/ws` enregistrées ;
- aucun événement `query_data` ou `endpoint=queryData` correspondant au refresh fautif n'apparaît dans l'extrait transmis.

**Interprétation :** les 501 sur l'API quota sont réels mais concernent une route différente de `/api/ds/query`; leur relation avec le HTTP 400 du panneau n'est pas établie. L'absence de trace de `queryData` dans cet extrait ne permet pas de conclure que la requête n'a pas atteint Grafana, car le refresh n'est pas encore corrélé à un identifiant/horodatage précis dans les logs.

**Diagnostic suivant :** utiliser les outils développeur Chrome → onglet Network, filtre `ds/query`, vider la liste, déclencher un seul `Refresh` dans Query Inspector, puis sélectionner la requête `api/ds/query`. Consigner son statut HTTP, l'onglet Response, et le payload Request (expression et champs de plage). Ne jamais partager les en-têtes `Cookie`, `Authorization`, jetons ou données d'identification. Cette capture réseau permettra d'établir si le 400 provient du backend Grafana, de son plugin ou d'une couche intermédiaire de Codespaces.

#### 11.14 Capture réseau Chrome de la requête navigateur — HTTP 400

Le 5 décembre 2026, l'utilisateur a relevé la requête dans Chrome DevTools → Network :

- URL : `POST https://<codespace>-3000.app.github.dev/api/ds/query?ds_type=prometheus&requestId=SQR100` ;
- statut : `400 Bad Request` ;
- `content-length: 0` dans la réponse ;
- `x-served-by: tunnels-prod-rel-uks1-v3-cluster` ;
- date de la réponse : `Sat, 05 Dec 2026 09:42:11 GMT` ;
- `referer` : dashboard `/d/pme-overview/pme-vue-generale` ;
- en-têtes fonctionnels visibles : `x-dashboard-uid=pme-overview`, `x-datasource-uid=prometheus`, `x-panel-id=1`, `x-panel-plugin-id=stat`, `x-panel-title=Cibles UP`, `x-plugin-id=prometheus` ;
- payload résumé : plage d'une heure et requête `sum(up)` sur le datasource UID `prometheus` ;
- le corps de réponse réseau est vide.

Le header `x-served-by` indique que la requête a transité par l'infrastructure de transfert de port GitHub Codespaces. Il ne prouve pas à lui seul que le 400 a été généré par le relais : le backend Grafana peut également répondre à travers ce relais. La corrélation par logs Grafana au même instant reste nécessaire.

**Alerte de sécurité :** la capture initialement partagée contenait des cookies de session Grafana et de transfert de port Codespaces. Les valeurs brutes ne sont volontairement pas recopiées dans ce journal. L'utilisateur a été averti de considérer ces cookies comme compromis. Mesures recommandées : dans Grafana Administration → Users and access → Users → compte `admin` → Sessions, utiliser `Force logout from all devices` pour invalider toutes les sessions Grafana ; changer également le mot de passe administrateur ; effacer les données du site Grafana dans le navigateur ; vérifier que le port Codespaces 3000 est `Private`. La documentation Grafana décrit explicitement la révocation de session depuis la section Sessions, et la documentation GitHub indique que les cookies d'authentification des ports privés expirent après trois heures. Le nouveau mot de passe ne doit pas être communiqué dans le chat. Les valeurs brutes des cookies ne sont volontairement pas recopiées. Aucun secret ni cookie n'est stocké dans ce document.

**Suite du diagnostic après sécurisation :**
1. vérifier que le port 3000 est Private dans Codespaces ;
2. vérifier que l'accès Grafana fonctionne après reconnexion avec les nouvelles informations d'authentification ;
3. capturer uniquement l'onglet `Payload` (Request Payload) et le corps `Response` dans Network pour un nouvel appel `api/ds/query` ; ne plus partager l'onglet Headers ;
4. corréler l'heure UTC exacte de ce nouvel appel avec les logs Grafana (`query_data` / `plugin.prometheus`) pour déterminer si le 400 est émis par Grafana ou par le relais en amont.

Aucun changement applicatif ou Kubernetes supplémentaire n'a été exécuté à la suite de cette capture.

