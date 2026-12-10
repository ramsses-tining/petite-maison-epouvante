# Tableaux de bord de supervision PME

## Objectif

La pile Prometheus/Grafana expose quatre dashboards opérationnels principaux, complétés par une vue Kafka/Strimzi pour les environnements où l'opérateur Strimzi est déployé. Les vues utilisent les métriques réellement émises par FastAPI, Keycloak, PostgreSQL Exporter, Prometheus et le consommateur Kafka. Aucun compteur de test n'est injecté artificiellement dans Prometheus : le scénario de refus de connexion déclenche une authentification réellement rejetée par Keycloak.

Les tableaux de bord servent au pilotage opérationnel du laboratoire et à la validation des signaux applicatifs. Ils complètent les journaux d'audit et ne remplacent pas une supervision de production avec rétention, alerting et procédures d'astreinte adaptés.

## Dashboards provisionnés

| Dashboard | UID Grafana | Finalité |
|---|---|---|
| PME - Vue générale | \`pme-overview\` | Santé des services, activité API, latence, authentification, PostgreSQL, Kafka et alertes |
| PME - Sécurité & authentification | \`pme-security-auth\` | Connexions Keycloak acceptées/refusées, codes d'erreur, refus 401/403 de l'API |
| PME - Kafka & Outbox | \`pme-kafka-outbox\` | Événements traités, retries, doublons, DLQ et retard par topic |
| PME - Infrastructure & base de données | \`pme-infrastructure\` | Cibles Prometheus, disponibilité PostgreSQL, connexions, transactions et activité de lecture |
| PME - Kafka Strimzi HA | \`pmeKafkaStrimziHa\` | Santé des brokers et contrôleurs, partitions et distribution Kafka dans un environnement Strimzi |

Les cinq fichiers JSON sont stockés sous \`infra/observability/grafana/dashboards/\`. Le fournisseur Grafana les charge depuis le répertoire monté ; il ne faut pas faire de modifications qui restent uniquement dans l'interface.

Le dashboard **PME - Infrastructure & base de données** présente ses huit indicateurs principaux sur deux lignes de quatre cartes (largeur de six colonnes Grafana chacune). Les graphiques commencent sous ces KPI. Cette disposition évite des cartes trop étroites qui masqueraient les titres ou les valeurs sur un écran desktop standard ; le contrôle Chromium CI utilise une fenêtre de 1 600 × 1 080 pixels.

La vue Kafka/Strimzi est complémentaire : elle est destinée à un environnement avec les métriques de l'opérateur Strimzi et des brokers en haute disponibilité. Le profil K3d de démonstration utilise actuellement Kafka mono-instance ; il ne faut donc pas s'attendre à des séries Strimzi actives dans ce profil.

Tous les dashboards utilisent la datasource Prometheus de UID stable \`prometheus\`. Les fichiers sont chargés par le fournisseur \`PME\` dans le dossier \`Petite Maison\`.

## Dictionnaire des métriques

### API FastAPI

| Métrique | Usage |
|---|---|
| \`http_requests_total\` | Compteur de requêtes par handler normalisé, méthode et code HTTP |
| \`http_request_duration_seconds_bucket\` | Histogramme de durée pour calculer p50, p95 et p99 |
| \`http_requests_inprogress\` | Nombre de requêtes actuellement en cours (instrumentation FastAPI) |

Les statuts HTTP exacts sont conservés avec \`should_group_status_codes=False\`, ce qui rend possible la distinction entre :
- \`401\` : la requête ne présente pas d'identité valide ou ne présente pas de jeton ;
- \`403\` : l'identité est reconnue, mais la permission nécessaire est absente ;
- \`5xx\` : erreur côté serveur.

Les routes sont normalisées par l'Instrumentator. Aucun ID de commande, nom d'utilisateur, adresse e-mail, jeton, cookie ou paramètre libre n'est collecté comme label.

Les routes techniques \`/health\`, \`/ready\` et \`/metrics\` restent exclues des métriques métier.

### Keycloak

| Métrique | Usage |
|---|---|
| \`keycloak_user_events_total\` | Compteur d'événements utilisateur Keycloak |
| \`up{job="keycloak"}\` | Santé de la cible de métriques Keycloak |

Les événements activés sont \`login\`, \`logout\`, \`refresh_token\` et \`code_to_token\`. Les dimensions sont limitées au realm, au type d'événement et à l'erreur rapportée par Keycloak. Le label \`error=""\` distingue une authentification acceptée ; \`error!=""\` distingue un événement de connexion en échec.

Aucun nom d'utilisateur, adresse e-mail, sujet OIDC, session ou jeton ne doit apparaître dans les labels. Le compteur est agrégé par instance et remis à zéro au redémarrage du serveur.

### PostgreSQL

Le job \`postgres\` scrappe \`postgres_exporter\`, qui utilise le compte dédié \`pme_exporter\` et le rôle de lecture \`pg_monitor\`.

| Métrique | Usage |
|---|---|
| \`pg_up\` | Connexion de l'exporter à PostgreSQL |
| \`pg_stat_database_numbackends\` | Nombre de connexions backend |
| \`pg_stat_database_xact_commit\` | Transactions validées |
| \`pg_stat_database_xact_rollback\` | Transactions annulées |
| \`pg_stat_database_blks_hit\` | Blocs lus depuis le cache partagé |
| \`pg_stat_database_blks_read\` | Blocs lus depuis le stockage |

### Collecte Prometheus par Pod pour l'API et Kafka sous Kubernetes

Les compteurs Prometheus FastAPI et Kafka sont locaux à chaque processus. Les Deployments `api` et `order-audit-consumer` peuvent avoir plusieurs réplicas : une collecte via leur Service ClusterIP unique peut interroger un seul Pod à chaque scrape et masquer les requêtes ou événements observés par les autres réplicas.

Dans Kubernetes, deux Services headless publient les adresses de tous les Pods prêts :

- `api-headless` pour les réplicas FastAPI sur le port 8000 ;
- `order-audit-consumer-headless` pour les consommateurs Kafka sur le port 9109.

La découverte DNS-SD Prometheus crée une cible distincte par Pod et actualise ces listes toutes les cinq secondes. Le dashboard et les scénarios de validation agrègent ensuite les compteurs de toutes les cibles avec `sum(...)`. Cela rend notamment fiable la vérification d'une augmentation de `http_requests_total{status="401"}` quelle que soit la réplique API qui a reçu la requête anonyme.

Les Services ClusterIP `api` et `order-audit-consumer` restent disponibles pour les usages applicatifs ; seule la collecte métrique utilise les Services headless. Le script de déploiement redémarre Prometheus après l'application des ConfigMaps montés via `subPath`, puis vérifie que les deux réplicas API et les deux consommateurs Kafka sont chacun exposés comme cibles UP avant de poursuivre la recette.

### Kafka / Outbox

| Métrique | Usage |
|---|---|
| \`pme_order_events_processed_total\` | Événements persistés dans le journal d'audit |
| \`pme_order_events_retried_total\` | Messages envoyés vers le topic de reprise |
| \`pme_order_events_duplicated_total\` | Doublons détectés et ignorés sur event_id |
| \`pme_order_events_dead_lettered_total\` | Messages envoyés dans la DLQ |
| \`pme_order_events_consumer_lag\` | Retard du consommateur par topic et partition |
| \`up{job="kafka-order-audit-consumer"}\` | Disponibilité du point d'export des métriques |

La chaîne est une livraison **au moins une fois**, avec idempotence du consommateur. Elle n'est pas présentée comme une garantie exactly-once globale.

Les compteurs du consommateur sont remis à zéro à son redémarrage. Pour les volumes récents, utiliser \`increase(...[1h])\) ou \`rate(...[5m])\), et pour les totaux depuis le démarrage utiliser la valeur du compteur.

## Scénario de refus d'authentification

### Ce que fait la sonde

Le script \`scripts/simulate_keycloak_failed_login.py\` est une sonde d'intégration destinée à un environnement de test isolé :

1. Il obtient un jeton d'administration Keycloak depuis les variables d'environnement.
2. Il crée un utilisateur de sonde temporaire avec un nom aléatoire.
3. Il relève la valeur de référence du compteur Keycloak des erreurs de connexion et du compteur HTTP 401 FastAPI.
4. Il déclenche une requête anonyme vers \`GET /auth/me\` et vérifie que l'API répond bien HTTP 401.
5. Il ouvre un vrai flux Authorization Code + PKCE sur le client public \`pme-web\`.
6. Il soumet le formulaire de connexion avec le compte de sonde et un mot de passe volontairement incorrect.
7. Il vérifie qu'aucun code d'autorisation n'est délivré et que Keycloak réaffiche le formulaire après le refus.
8. Il attend le scrape Prometheus suivant et vérifie que le compteur \`keycloak_user_events_total{event="login",error!=""}\` a progressé.
9. Il vérifie aussi que le compteur HTTP exact \`http_requests_total{status="401"}\` a progressé.
10. Il supprime l'utilisateur de sonde dans un bloc \`finally\`, que le test réussisse ou échoue.

La sonde ne se connecte pas avec \`client-demo\` ou \`admin-demo\`, ne change aucun mot de passe métier et ne publie aucune identité personnelle dans les métriques. Elle n'exécute qu'une seule tentative erronée afin de ne pas provoquer de verrouillage de compte.


### Détection de l'URL dans Kubernetes et Codespaces

Le déploiement ne doit pas imposer \`localhost\` au contrôle OIDC : l'émetteur publié par Keycloak dépend de l'environnement. Le script \`scripts/k8s-demo.sh\` lit donc \`KEYCLOAK_PUBLIC_URL\` dans le ConfigMap \`pme-public-urls\`, créé par \`scripts/bootstrap-k8s-demo.sh\` :

- dans GitHub Codespaces, l'URL publique utilise HTTPS et le domaine de transfert du Codespace ;
- en exécution locale, l'URL utilise l'adresse HTTP locale configurée par le bootstrap.

La sonde utilise cette URL publique pour la découverte OIDC et le formulaire de connexion, afin que l'émetteur attendu corresponde exactement à celui annoncé par Keycloak. Les opérations d'administration Keycloak restent sur le port-forward interne \`http://127.0.0.1:8081\`. Il n'est donc pas nécessaire de définir manuellement \`KEYCLOAK_PUBLIC_URL\` avant de lancer \`bash scripts/k8s-demo.sh\`.

Dans Codespaces, le port Traefik `18765` reste privé par défaut et peut être modifié avec `PME_EDGE_PORT`. La sonde ajoute l'en-tête `X-Github-Token` exclusivement à partir du `GITHUB_TOKEN` éphémère fourni par la session Codespaces (préfixe attendu `ghu_`). `GH_TOKEN` et `gh auth token` sont des identifiants GitHub CLI/API et ne remplacent pas le jeton d'accès du tunnel. Si `GITHUB_TOKEN` est absent ou n'a pas le format de session Codespaces attendu, la sonde s'arrête explicitement au lieu d'envoyer un jeton inadapté.

L'en-tête n'est envoyé qu'au nom d'hôte HTTPS exact du port `PME_EDGE_PORT` (18765 par défaut) et n'est jamais propagé vers un autre hôte lors d'une redirection. Aucun jeton n'est affiché ni écrit sur disque. Le port ne doit pas être rendu public pour contourner ce contrôle.

En cas d'erreur HTTP pendant la découverte OIDC distante, la sonde affiche les en-têtes de diagnostic non sensibles `Server`, `Content-Type`, `Via` et `X-Served-By`, sans afficher le corps HTML. Un marqueur `X-Served-By` permet d'identifier une réponse de la passerelle Codespaces ; un serveur `Traefik` oriente plutôt vers un problème de route Ingress. Cette distinction évite de confondre un refus du tunnel avec un 404 de l'application.
### Exécution locale dans un environnement de test

Le script nécessite :
- Keycloak actif avec l'import du realm PME ;
- le client public \`pme-web\` et le flux Authorization Code + PKCE ;
- les métriques utilisateur Keycloak activées ;
- Prometheus démarré et la cible Keycloak à l'état UP ;
- \`KEYCLOAK_ADMIN_PASSWORD\` défini localement sans être affiché.

Exemple de commande depuis la racine du dépôt :

\`\`\`bash
KEYCLOAK_PUBLIC_URL=http://localhost:8081 \\
API_BASE_URL=http://127.0.0.1:8000 \\
PROMETHEUS_URL=http://127.0.0.1:9090 \\
uv run --project backend --locked --extra dev \\
  python scripts/simulate_keycloak_failed_login.py
\`\`\`

Le mot de passe administrateur est lu depuis l'environnement. Ne jamais le passer en argument, ne pas l'ajouter au dépôt et ne pas le transmettre dans un journal de test.

### Ce qui doit apparaître dans Grafana

Dans **PME - Sécurité & authentification** :
- le compteur **Logins refusés · 24 h** doit augmenter après la sonde ;
- le panneau **Échecs login / min** peut afficher un pic sur la fenêtre de cinq minutes ;
- le panneau **Codes de refus Keycloak** présente le code d'erreur émis par Keycloak, si le serveur le fournit ;
- le panneau **401 API · 24 h** augmente après le test anonyme de \`/auth/me\`.

Les panneaux de taux utilisent une fenêtre glissante de cinq minutes et peuvent revenir à zéro après la période de test. Les compteurs de volume sur 24 heures sont plus adaptés pour conserver la visibilité de l'événement pendant la campagne, tant que les échantillons sont retenus par Prometheus.

Un refus Keycloak et un HTTP 401 API sont deux signaux différents : le premier correspond au formulaire d'authentification, le second à une requête adressée à l'API sans identité valide. Un HTTP 403 doit être interprété comme un refus d'autorisation, pas comme un échec de mot de passe.

### Diagnostic du rendu dans le navigateur Grafana

La recette serveur `scripts/check_observability_stack.py` vérifie la version de Grafana, l'état de la datasource, les quatre dashboards, toutes leurs expressions PromQL et plusieurs résultats numériques via l'API Grafana. Elle prouve que le backend Grafana peut interroger Prometheus ; elle ne remplace pas la vérification du rendu dans le navigateur au travers du port privé Codespaces.

Si un panneau affiche `No data` alors que la datasource indique qu'elle a interrogé Prometheus avec succès :

1. Dans le dashboard, choisir une plage récente (par exemple `Last 15 minutes` ou `Last 1 hour`) puis utiliser le bouton **Refresh** du dashboard.
2. Ouvrir le menu du panneau concerné, puis **Inspect / Query inspector**.
3. Dans l'onglet **Query**, cliquer sur **Refresh** dans l'inspecteur : l'inspecteur ne déclenche pas automatiquement une nouvelle requête à son ouverture.
4. Consulter l'onglet **Data** pour voir les frames réellement retournées et l'onglet **Stats** pour le nombre de lignes retournées.
5. Pour le panneau **Cibles UP**, l'expression de contrôle est `sum(up)`. Dans le laboratoire K3d complet, le résultat attendu est au moins `7` (Prometheus, deux réplicas API, PostgreSQL exporter, Keycloak et deux consommateurs Kafka).

Si l'API Grafana renvoie des frames numériques mais que le panneau reste vide, relever le JSON du panneau (requête, transformations, type de visualisation) et le contenu de l'onglet **Data**. Si l'API Grafana renvoie zéro frame, comparer la même expression dans **Explore** sur la datasource `prometheus` et vérifier la plage temporelle. La documentation Grafana précise que le bouton Refresh de Query inspector déclenche la requête et que l'onglet Data affiche les données brutes retournées ([Panel inspector](https://grafana.com/docs/grafana/latest/visualizations/panels-visualizations/panel-inspector/)).

## Alertes

Une règle \`PmeApiAuthDenialsHigh\` est ajoutée dans les configurations Prometheus Compose et K3s. Elle passe à l'état Pending/Firing si le débit des réponses 401/403 de FastAPI dépasse 0,1 réponse/s pendant cinq minutes. Cela représente environ six refus par minute ; une tentative de démonstration unique n'est donc pas censée déclencher une alerte.

La règle existante \`PmeKeycloakLoginFailuresHigh\` observe séparément les échecs de login Keycloak. Les règles sont consultables dans Prometheus. Sans Alertmanager, elles ne déclenchent pas de notification e-mail ou Slack.

## Vérification automatique dans la CI

Le statut de provisioning est vérifié par la disponibilité du dashboard dans l'API Grafana, son UID, son titre, son contenu (panneaux, datasource et cibles PromQL) et l'exécution des requêtes. Le champ `meta.provisioned` renvoyé par `GET /api/dashboards/uid/:uid` est une métadonnée de réponse Grafana qui peut ne pas être renseignée de la même façon selon le mode de stockage/provider ; il ne constitue donc pas à lui seul un critère bloquant.

Après le démarrage de la pile de supervision, le workflow CI :
- exécute le scénario de refus réel sur le compte de sonde ;
- attend que Prometheus récupère l'événement Keycloak et le HTTP 401 ;
- exécute \`scripts/check_observability_stack.py\` ;
- vérifie l'API Grafana, l'UID de la datasource, les quatre dashboards principaux servis par leur UID/titre/contenu et leurs références datasource ;
- ne dépend pas du booléen `meta.provisioned`, qui n'est pas renseigné uniformément par les différents providers/versions Grafana ;
- exécute et valide toutes les expressions PromQL des quatre dashboards via l'API Grafana ;
- exécute des requêtes de santé représentatives via l'API Grafana et l'API Prometheus ;
- vérifie que les compteurs Keycloak LOGIN_ERROR et FastAPI HTTP 401 ont progressé après la sonde réelle.

Le contrôle API est complété par Playwright/Chromium : les quatre dashboards sont ouverts dans l'interface Grafana, les réponses navigateur `/api/ds/query` sont contrôlées, chaque résultat doit contenir des points numériques et aucun panneau ne doit afficher « No data ». Le workflow K3d exécute aussi les parcours boutique/OIDC depuis l'origine Traefik commune, avec l'API d'administration Keycloak sur son port privé séparé. Le tunnel GitHub privé du Codespace utilisateur lui-même reste une frontière externe au runner CI et devra être confirmé dans le navigateur du Codespace après la mise à jour.

## Résultats de validation CI — 5 décembre 2026

La PR #126 a été validée par les workflows GitHub Actions sur le commit `28732853df1002598c5217470ba2dbe50211eecd`.

| Contrôle | Résultat observé |
|---|---|
| Tests qualité / API | Succès : Ruff, formatage, tests unitaires/API, rapport JUnit et couverture |
| Validation Kustomize | Succès |
| Dev Container Codespaces | Succès |
| Runtime K3d éphémère | Succès : déploiement/test et nettoyage du cluster temporaire |
| CodeQL Python | Succès |
| Gitleaks | Succès |
| Analyse des workflows (zizmor) | Succès |
| Trivy dépendances, configurations et images | Succès |
| Build/intégration services | Succès, 36/36 étapes |

Détails de l'intégration supervision :
- les cinq cibles Prometheus attendues sont toutes `UP` ;
- les dix règles Prometheus attendues sont chargées ;
- le dashboard principal est accessible dans Grafana et retourne 19 panneaux ;
- la datasource Prometheus est confirmée avec UID `prometheus` et URL interne attendue ;
- les quatre dashboards sont servis par l'API Grafana :
  - `pme-overview` : 19 panneaux, 23 expressions ;
  - `pme-security-auth` : 13 panneaux, 13 expressions ;
  - `pme-kafka-outbox` : 15 panneaux, 17 expressions ;
  - `pme-infrastructure` : 14 panneaux, 17 expressions ;
- les **70 expressions PromQL** ont été exécutées et acceptées par l'API Grafana.

Résultats de la sonde d'authentification :
- l'API FastAPI a refusé la requête anonyme `GET /auth/me` en HTTP 401 ;
- Keycloak a refusé l'authentification OIDC du compte éphémère (aucun code OAuth retourné) ;
- le compteur Keycloak `LOGIN_ERROR` a progressé de `0` à `1` dans Prometheus ;
- le compteur FastAPI HTTP 401 a progressé de `0` à `1` dans Prometheus ;
- le compte Keycloak temporaire a été supprimé par le bloc de nettoyage du script.

La simulation a donc produit des événements réels sur les services de test et vérifié leur collecte Prometheus ; aucune valeur artificielle n'a été injectée dans les métriques. Les comptes métier `client-demo` et `admin-demo` n'ont pas été utilisés.

Liens des exécutions :
- [CI backend / intégration — run 47516804543](https://github.com/ramsses-tining/petite-maison-epouvante/actions/runs/47516804543)
- [Security — run 47516804560](https://github.com/ramsses-tining/petite-maison-epouvante/actions/runs/47516804560)
- [K3d runtime — run 47516804559](https://github.com/ramsses-tining/petite-maison-epouvante/actions/runs/47516804559)

Ces résultats valident le comportement API de Grafana/Prometheus en réseau interne CI. Ils ne valident pas le rendu visuel via le tunnel navigateur GitHub Codespaces ; le HTTP 404 observé dans l'ancien Codespace reste un sujet distinct à réexaminer lors du prochain accès au cluster utilisateur.

## Mise à jour du cluster K3s existant après fusion

### Profil local Codespaces / K3d

Pour actualiser un laboratoire K3d déjà créé, synchroniser d'abord la branche `develop`, puis exécuter depuis la racine du dépôt :

```bash
bash scripts/k8s-demo.sh
```

Le script reconstruit les images API et frontend depuis le code local. Avant l'import K3d, il attend que l'appel exact \`docker exec <nœud> /bin/ctr --address /run/k3s/containerd/containerd.sock version\` réussisse sur chaque serveur et agent. La commande est gardée sur une seule invocation shell avec une continuation Bash correcte ; un message \`No help topic for '\\\\'\` est une erreur de syntaxe/arguments et ne constitue jamais une validation du runtime. Il effectue jusqu'à trois tentatives d'import, puis vérifie la présence des deux tags sur chaque nœud. Ce contrôle intègre le diagnostic qui a permis d'identifier le binaire réellement disponible dans l'image K3s ; il n'utilise pas les sous-commandes \`k3s ctr\` ou \`k3s crictl\` qui ne fonctionnaient pas dans le conteneur testé.

Le script importe ensuite les images dans le cluster, applique l'overlay de démonstration et redémarre explicitement les Deployments `api`, `frontend` et `prometheus`. Ce redémarrage est nécessaire parce que les images locales conservent leurs tags et que la configuration Prometheus utilise des montages `subPath`. Le script attend ensuite les rollouts, vérifie le catalogue à six références et alimente les métriques du scénario Codespaces. Il ne supprime pas les volumes.

Cette procédure concerne le cluster local K3d. Elle ne remplace pas l'épinglage par digest des images GHCR décrit ci-dessous pour un déploiement fondé sur les manifests Kubernetes de base.

Le bootstrap K3s crée le ConfigMap \`pme-grafana-dashboards\` depuis l'ensemble du dossier \`infra/observability/grafana/dashboards\`. Pour un cluster de démonstration déjà créé avant cette modification, il faudra actualiser uniquement ce ConfigMap après la fusion :

\`\`\`bash
.local/bin/kubectl --context k3d-pme-demo -n pme-demo \\
  create configmap pme-grafana-dashboards \\
  --from-file=infra/observability/grafana/dashboards \\
  --dry-run=client -o yaml \\
| .local/bin/kubectl --context k3d-pme-demo -n pme-demo apply -f -
\`\`\`

Le volume du dashboard est monté comme répertoire, contrairement au fichier datasource monté par \`subPath\`. Le fournisseur est configuré pour relire les fichiers périodiquement ; il ne faut donc pas redémarrer les services applicatifs ni relancer le bootstrap complet pour actualiser les JSON. Après application, attendre le rafraîchissement du volume Kubernetes et du fournisseur Grafana, puis vérifier les quatre UID principaux via l'API Grafana.

### Mise à jour des alertes Prometheus

Le ConfigMap `pme-prometheus-config` contient à la fois `prometheus.yml` et `alerts.yml`. Dans le Deployment, ces fichiers sont montés chacun avec `subPath`. Après avoir extrait et appliqué uniquement le document ConfigMap `pme-prometheus-config` depuis `deploy/k8s/base/configmap.yaml`, il faudra redémarrer uniquement le Deployment Prometheus afin qu'il monte les fichiers actualisés, puis attendre son rollout et vérifier `/api/v1/rules`. Ne pas redémarrer PostgreSQL, Kafka, Keycloak ou les services applicatifs pour cette seule mise à jour des règles.

### Mise à jour de l'image API pour les statuts HTTP exacts

Le Deployment K3s API référence une image GHCR épinglée à la fois par tag et par digest dans `deploy/k8s/base/application.yaml`. Cette PR modifie l'instrumentation FastAPI pour exposer les codes HTTP exacts 401/403 au lieu de les agréger en classe 4xx. Le cluster K3s existant ne recevra pas cette modification simplement en actualisant les ConfigMaps.

Après fusion dans `develop`, le workflow `.github/workflows/develop-images.yml` attend la réussite de CI et Security sur le même SHA, puis publie l'image API de développement avec des tags `develop` et `sha-<commit>`. Pour conserver la politique d'images épinglées, le déploiement K3s devra recevoir le digest SHA-256 de cette nouvelle image (pas uniquement le tag mobile `develop`). La référence épinglée de `deploy/k8s/base/application.yaml` devra alors être mise à jour dans une PR de déploiement distincte ; après fusion, le Deployment `api` sera actualisé et son rollout contrôlé. Les panneaux HTTP 401/403 de Grafana ne seront pleinement alimentés dans K3s qu'après ce déploiement de la nouvelle image API.

Les métriques Keycloak LOGIN_ERROR, elles, dépendent du serveur Keycloak et de sa configuration d'événements déjà activée ; elles ne nécessitent pas cette nouvelle image API.

**État de cette PR :** aucun ConfigMap ni Deployment du Codespace/K3s utilisateur n'a été appliqué ou redémarré. L'actualisation des ressources du cluster est volontairement différée jusqu'à la reprise du Codespace, après fusion et publication de l'image API.


## Modes de requête des panneaux et contrôle des données

Les fichiers JSON déclarent explicitement le mode de chaque cible Prometheus pour éviter qu'un panneau dépende d'un défaut implicite du datasource plugin :

- les panneaux **Stat** utilisent une requête instantanée (`instant: true`, `range: false`, `format: table`) ;
- les panneaux **Time series** utilisent une plage temporelle (`instant: false`, `range: true`, `format: time_series`) ;
- les expressions qui peuvent légitimement ne produire aucune série pendant une période calme utilisent `or vector(0)`, afin d'afficher zéro plutôt que l'état « No data ». Cette valeur de repli ne simule pas un événement ; elle indique seulement l'absence de série correspondante.

Le contrôle `scripts/check_observability_stack.py` reproduit désormais les modes utilisés par les panneaux : il exécute les Stat en instantané et les graphiques sur une plage réelle de six heures. Pour chaque expression, il vérifie le statut Grafana, l'absence d'erreur, la présence d'une frame et d'au moins un point numérique. Un HTTP 200 sans valeur exploitable ne suffit donc plus à faire passer la recette.

En cas d'écart entre l'API et l'interface, ouvrir un panneau Grafana → **Inspect → Data** et **Inspect → Query**. Comparer l'expression, la datasource `prometheus`, le mode instantané/plage, la période du tableau de bord et les valeurs brutes. Vérifier également que le navigateur est bien sur l'instance Grafana du Codespace courant. Le fait qu'une requête instantanée réponde correctement ne prouve pas à lui seul qu'une requête range/time-series fonctionne.
