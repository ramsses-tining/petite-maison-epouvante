# Supervision locale avec Prometheus et Grafana

## Vue d'ensemble — collecte des métriques

Cette pile fonctionne dans le réseau Docker et n'est activée qu'avec le profil Compose `observability`. Seuls les navigateurs privés de Codespaces accèdent aux interfaces Grafana et Prometheus.

```mermaid
flowchart LR
    api["🛡️ FastAPI<br/>/metrics"] --> prometheus["📈 Prometheus"]
    pg[("🗄️ PostgreSQL")] --> exporter["🐘 postgres_exporter<br/>rôle pg_monitor"]
    exporter --> prometheus
    keycloak["🪪 Keycloak<br/>management:9000/metrics"] --> prometheus
    prometheus --> grafana["📊 Grafana<br/>PME - Vue générale"]
    prometheus --> alerts["🚨 Règles Prometheus"]
    browser["🌐 Navigateur Codespaces"] -->|"Port privé 3000"| grafana
    browser -->|"Port privé 9090"| prometheus
    classDef client fill:#EAF3FF,stroke:#3B82F6,color:#1E3A8A;
    classDef service fill:#EAF7F0,stroke:#299764,color:#14532D;
    classDef data fill:#F4EEFF,stroke:#8B5CF6,color:#4C1D95;
    class browser client;
    class api,exporter,keycloak,prometheus,grafana,alerts service;
    class pg data;
```

## 1. Composants installés

| Composant | Version | Rôle |
|---|---|---|
| Prometheus | `v3.17.0-rc.0-distroless` (préversion temporaire) | Collecte, stockage local et règles d'alerte |
| Grafana PME | `13.4.0-pme.4` (base distroless) | Tableau de bord provisionné |
| postgres_exporter | `v0.21.1` | Métriques PostgreSQL |
| Instrumentator FastAPI | `8.1.0` | Métriques HTTP de l'API |
| Client Prometheus Python | `0.26.0` | Exposition des métriques |

Les images de conteneur sont épinglées par digest SHA-256 dans `compose.yaml`. Prometheus utilise temporairement la préversion `v3.17.0-rc.0-distroless` pour bénéficier du correctif `golang.org/x/net` ; repasser sur une version stable corrigée dès la sortie de la 3.17.0 finale. Grafana utilise une image PME `13.4.0-pme.4`, construite depuis l'image officielle distroless 13.4.0. Depuis Grafana 13.2, la datasource Prometheus est un plugin autonome situé sous `data/plugins-bundled` ; il est conservé dans l'image finale, tandis que les plugins intégrés non utilisés par le projet (Tempo, Loki, Jaeger, MySQL, PostgreSQL, MSSQL, Pyroscope et autres) sont supprimés au build. Les quatre dashboards et toutes leurs expressions PromQL utilisent exclusivement Prometheus ; le contrôle `scripts/check_observability_stack.py` vérifie le plugin via `/api/plugins` puis exécute les requêtes à travers `/api/ds/query`. Le paramètre `GF_PLUGINS_PREINSTALL_AUTO_UPDATE=false` empêche une mise à jour non épinglée du plugin au démarrage. La base Grafana 13.4.0 embarque OpenFGA 1.23.0, qui corrige le CVE-2026-137181 signalé par Trivy sur la base 13.3.2. Un stage BusyBox temporaire et épinglé filtre les fichiers ; il n'est pas copié dans l'image finale, qui reste distroless sans shell. Le compte PostgreSQL `pme_exporter` est distinct du compte applicatif et ne reçoit que le rôle `pg_monitor`.

## 2. Métriques collectées

- **FastAPI** : volume des requêtes HTTP, méthode, code de statut exact (401/403/429/5xx), route normalisée, durée et requêtes en cours.
- **PostgreSQL** : disponibilité, connexions, commits/rollbacks, blocs lus depuis le cache et depuis le stockage.
- **Keycloak** : métriques techniques et événements agrégés de connexion acceptée/refusée.
- **Kafka / Outbox** : événements traités, retries, doublons ignorés, messages DLQ et lag du consommateur.
- **Prometheus** : état de collecte des cibles, exécution des règles et nombre d'alertes actives.

Les métriques d'événements Keycloak sont activées explicitement avec la fonctionnalité `user-event-metrics`. La configuration collecte seulement `login`, `logout`, `refresh_token` et `code_to_token`. Les dimensions sont limitées au realm ; aucun nom d'utilisateur, adresse e-mail, identifiant de session ou jeton n'est publié comme label. Le label `error` permet de distinguer les connexions refusées (par exemple des identifiants invalides) des connexions réussies.

Le compteur `keycloak_user_events_total` est agrégé par instance et remis à zéro au redémarrage de Keycloak. Il sert à observer des tendances et des volumes, pas à reconstituer le parcours d'un utilisateur individuel. Ces compteurs dépendent des événements effectivement émis par Keycloak et ne remplacent pas les journaux d'audit.

Les labels HTTP utilisent les routes normalisées. La configuration de l'Instrumentator conserve le code de statut exact (`should_group_status_codes=False`) afin de distinguer 401, 403, 404 et 5xx. Aucun identifiant client, nom d'utilisateur, jeton, adresse e-mail, identifiant de session ou SKU n'est ajouté aux métriques.

## 3. Dashboards Grafana

Quatre dashboards sont provisionnés depuis `infra/observability/grafana/dashboards/` et utilisent tous la datasource Prometheus d'UID stable `prometheus` :

| Dashboard | UID | Contenu |
|---|---|---|
| PME - Vue générale | `pme-overview` | Santé des cibles, trafic API, erreurs 5xx, latence, authentification, PostgreSQL, Kafka et alertes |
| PME - Sécurité & authentification | `pme-security-auth` | Login Keycloak accepté/refusé, types d'erreur, HTTP 401/403 API et routes normalisées |
| PME - Kafka & Outbox | `pme-kafka-outbox` | Traitement, retries, doublons, DLQ et retard par topic |
| PME - Infrastructure & base de données | `pme-infrastructure` | Scrapes, PostgreSQL, connexions, transactions et activité de lecture |

Les compteurs de refus sont de vrais événements observés, pas des valeurs synthétiques générées par Grafana. Le scénario de validation `scripts/simulate_keycloak_failed_login.py` crée un utilisateur Keycloak éphémère, effectue un flux Authorization Code + PKCE avec un mot de passe faux, confirme le refus, attend l'augmentation du compteur `keycloak_user_events_total{event="login",error!=""}`, et supprime le compte. Il vérifie également qu'un appel anonyme à `/auth/me` produit et incrémente un HTTP 401 API. Le script ne touche pas aux comptes de démonstration `client-demo` et `admin-demo`.

Les panneaux de taux utilisent des fenêtres glissantes de cinq minutes. Les panneaux de volume utilisent `increase(...[1h])` ou `increase(...[24h])` afin de rester lisibles après une courte sonde. Les métriques Keycloak sont agrégées par realm et par type d'événement/erreur, jamais par utilisateur.

## 3. Accès et sécurité

| Service | Port | Exposition |
|---|---:|---|
| Grafana | 3000 | Port local transféré en Private |
| Prometheus | 9090 | Port local transféré en Private |
| postgres_exporter | 9187 | Réseau Docker uniquement |
| Keycloak management | 9000 | Réseau Docker uniquement |
| FastAPI /metrics | 8000 | Accessible à Prometheus sur le réseau Docker ; le port API reste privé |

Grafana exige un mot de passe administrateur local. Un service BusyBox séparé vérifie que le secret est renseigné avant le démarrage de Grafana, car l'image finale distroless ne possède pas de shell. L'accès anonyme et l'inscription publique sont désactivés. Le moteur expérimental Zanzana/OpenFGA est explicitement désactivé. PostgreSQL Exporter n'utilise pas le compte applicatif. Le port de management de Keycloak n'est pas publié sur l'hôte.

## 4. Données et alertes

Prometheus conserve sept jours de métriques, dans une limite de stockage de 512 Mo. Les règles suivantes sont provisionnées dans `infra/observability/prometheus/alerts.yml` :

| Alerte | Condition | Délai | Sévérité |
|---|---|---:|---|
| `PmeScrapeTargetDown` | Une cible surveillée est indisponible | 1 min | warning |
| `PmeApiServerErrors` | Plus de 5 % de réponses 5xx avec un trafic supérieur à 0,05 requête/s (environ 3/min) | 2 min | warning |
| `PmeApiAuthDenialsHigh` | Plus de 0,1 réponse HTTP 401/403 par seconde (environ 6/min) | 5 min | warning |
| `PmeApiLatencyP95High` | Latence p95 supérieure à 1,5 s avec un trafic significatif | 5 min | warning |
| `PmePostgresUnavailable` | L'exporter répond, mais `pg_up` vaut 0 | 1 min | critical |
| `PmeKeycloakLoginFailuresHigh` | Plus de 0,05 échec de login/s (environ 3/min) sur un realm | 5 min | warning |
| `PmeKafkaOrderConsumerDeadLettered` | Au moins un événement envoyé dans la DLQ pendant 5 min | 1 min | warning |
| `PmeKafkaOrderConsumerLagHigh` | Plus de 100 messages de lag pendant 5 min | 5 min | warning |
| `PmeKafkaOrderConsumerRetriesHigh` | Plus de 0,05 retry/s (environ 3/min) pendant 5 min | 5 min | warning |
| `PmePrometheusConfigReloadFailed` | Le dernier rechargement de configuration Prometheus a échoué | 1 min | warning |

Le taux d'erreurs utilise le ratio réel erreurs/requêtes et une garde de trafic minimale. Cela évite de masquer un taux supérieur à 5 % lorsque le trafic est inférieur à une requête par seconde, tout en évitant les divisions par zéro et les alertes sur une API inactive.

Les règles sont visibles dans Prometheus → **Alerts**. Le tableau Grafana affiche un compteur des alertes à l'état `firing`. Cette version n'inclut toujours pas Alertmanager : aucune notification e-mail, Slack ou Teams n'est envoyée. Une alerte active est donc visible dans les interfaces, mais ne déclenche pas encore de notification externe.

L'image Grafana 13.4.0 embarque OpenFGA 1.23.0 ou ultérieur. L'exception Trivy temporaire qui concernait OpenFGA 1.18.3 (`CVE-2026-137181`) a été supprimée ; aucun finding n'est ignoré pour cette dépendance.

## 5. Limites

- cAdvisor et les métriques CPU/mémoire des conteneurs ne sont pas inclus dans la première version pour limiter la consommation du Codespace.
- Les journaux ne sont pas centralisés.
- Les tableaux de bord sont destinés à la démonstration et au développement, pas à l'exploitation d'une production.
- Une fois le profil démarré, Prometheus et Grafana consomment des ressources jusqu'à leur arrêt.

Pour rendre une modification d'un dashboard durable, mettre à jour le JSON correspondant sous `infra/observability/grafana/dashboards/` dans une PR. Les quatre dashboards sont versionnés et le fournisseur recharge les fichiers toutes les 30 secondes ; Grafana peut écraser les changements faits uniquement dans l'interface. Pour la liste des panneaux, les requêtes et la sonde de refus d'authentification, consulter `docs/33-tableaux-de-bord-observabilite.md`.

Pour les commandes de démarrage, d'accès et d'arrêt, consulter [le guide Codespaces](15-demarrage-codespaces-et-authentification.md).


## 6. Précharger et contrôler les vues Grafana

La commande recommandée depuis le Codespace est :

```bash
bash scripts/observability-demo.sh
```

Elle démarre les profils Compose Kafka et observabilité, attend les endpoints de santé, puis génère des métriques issues de vrais échanges :

- plusieurs cycles de lecture du catalogue, des magasins et de toutes les disponibilités ;
- des refus HTTP 401 sur les routes API protégées sans jeton ;
- un événement Outbox publié puis traité par le consommateur Kafka, un doublon rejoué et un message envoyé dans la DLQ par le test d'intégration ;
- une tentative de connexion Keycloak refusée avec un compte éphémère, supprimé par le script après le test.

Le générateur `scripts/load_observability_demo_data.py` compare les compteurs HTTP de Prometheus avant et après le trafic. Il échoue si les lectures 2xx et les refus 401 ne sont pas observés dans le délai prévu. La sonde Kafka vérifie le traitement, l'idempotence et la DLQ ; la sonde Keycloak confirme l'augmentation de `keycloak_user_events_total`. Enfin, `scripts/check_observability_stack.py` valide les dashboards et des requêtes PromQL représentatives.

Le script ne pousse pas de valeurs artificielles dans Prometheus et ne réinitialise pas PostgreSQL. Il ne modifie ni panier client ni quantité de stock ; le test Kafka écrit un événement technique Outbox dédié. Les labels de métriques restent agrégés et ne contiennent aucune donnée d'identité.

Les services sont laissés en marche pour consulter les dashboards. Dans Codespaces, ouvrir les ports privés 3000 et 9090. Les données resteront soumises à la rétention locale de Prometheus (sept jours et limite de stockage configurée).

La CI exécute automatiquement le trafic API et le scénario Keycloak avant le contrôle Grafana. Le test Kafka et la vérification des cibles sont exécutés dans le job de runtime d'intégration. Ces données ne sont pas copiées vers ton Codespace : lance la commande ci-dessus une fois sur ton environnement pour obtenir les mêmes vues.


### Validation des panneaux Grafana

Les dashboards déclarent explicitement le mode de requête : instantané/table pour les Stat, plage temporelle/time-series pour les graphiques. Les requêtes qui peuvent ne pas avoir de série pendant une période inactive prévoient un repli PromQL à zéro. Le contrôle `scripts/check_observability_stack.py` exécute les deux modes via l'API Grafana et exige au moins un point numérique par expression.

Un second contrôle ouvre réellement Grafana avec Chromium via `npm run test:observability`. Il se connecte avec le compte de service de test, ouvre les quatre dashboards par UID, attend les requêtes `/api/ds/query` du navigateur, vérifie chaque résultat Prometheus et chaque point numérique, et échoue si un panneau affiche « No data ». Les workflows Compose et K3d exécutent cette vérification après avoir généré du trafic API et un refus de connexion Keycloak réel. Dans le workflow K3d, la boutique est aussi testée depuis le même hostname Traefik que Keycloak, tandis que l'API d'administration Keycloak reste utilisée par son port privé.

Le test du navigateur sur le runner CI vérifie l'interface de l'instance Grafana du laboratoire. Il ne peut pas se connecter à la session privée GitHub de ton Codespace ; le domaine de transfert privé lui-même reste donc à confirmer depuis ton navigateur personnel. Voir [le runbook des dashboards](33-tableaux-de-bord-observabilite.md) pour diagnostiquer un panneau affiché « No data ».
