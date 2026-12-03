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
| Grafana PME | `13.3.2-pme.1` (base distroless) | Tableau de bord provisionné |
| postgres_exporter | `v0.21.1` | Métriques PostgreSQL |
| Instrumentator FastAPI | `8.1.0` | Métriques HTTP de l'API |
| Client Prometheus Python | `0.26.0` | Exposition des métriques |

Les images de conteneur sont épinglées par digest SHA-256 dans `compose.yaml`. Prometheus utilise temporairement la préversion `v3.17.0-rc.0-distroless` pour bénéficier du correctif `golang.org/x/net` ; repasser sur une version stable corrigée dès la sortie de la 3.17.0 finale. Grafana utilise une image PME `13.3.2-pme.1`, construite depuis l'image officielle distroless 13.3.2, avec suppression des plugins tiers préinstallés non utilisés ; le moteur Grafana et les panneaux natifs restent. L'image finale n'embarque pas de shell. Le compte PostgreSQL `pme_exporter` est distinct du compte applicatif et ne reçoit que le rôle `pg_monitor`.

## 2. Métriques collectées

- **FastAPI** : volume des requêtes HTTP, méthode, statut, route normalisée et durée.
- **PostgreSQL** : disponibilité, connexions, statistiques des bases et indicateurs du serveur.
- **Keycloak** : métriques techniques du serveur et compteurs agrégés des événements de connexion.
- **Prometheus** : état de collecte des cibles et exécution des règles.

Les métriques d'événements Keycloak sont activées explicitement avec la fonctionnalité `user-event-metrics`. La configuration collecte seulement `login`, `logout`, `refresh_token` et `code_to_token`. Les dimensions sont limitées au realm ; aucun nom d'utilisateur, adresse e-mail, identifiant de session ou jeton n'est publié comme label. Le label `error` permet de distinguer les connexions refusées (par exemple des identifiants invalides) des connexions réussies.

Le compteur `keycloak_user_events_total` est agrégé par instance et remis à zéro au redémarrage de Keycloak. Il sert à observer des tendances et des volumes, pas à reconstituer le parcours d'un utilisateur individuel. Ces compteurs dépendent des événements effectivement émis par Keycloak et ne remplacent pas les journaux d'audit.

Les labels HTTP utilisent les routes normalisées. Aucun identifiant client, jeton, adresse e-mail ou SKU n'est ajouté aux métriques.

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

Prometheus conserve sept jours de métriques, dans une limite de stockage de 512 Mo. Les règles fournies détectent les cibles indisponibles et un taux d'erreurs HTTP serveur soutenu.

Les règles sont visibles dans l'interface Prometheus. Cette première version n'inclut pas Alertmanager : aucune notification e-mail, Slack ou Teams n'est envoyée.

Le finding `CVE-2026-137181` de la dépendance OpenFGA 1.18.3 est traité par une exception Trivy limitée au PURL concerné et expirant le 2 janvier 2027. Zanzana est forcé à `false` et son cache est désactivé ; le finding reste visible dans SARIF. L'exception devra disparaître lors de la mise à jour d'OpenFGA vers 1.23.0 ou ultérieure.

## 5. Limites

- cAdvisor et les métriques CPU/mémoire des conteneurs ne sont pas inclus dans la première version pour limiter la consommation du Codespace.
- Les journaux ne sont pas centralisés.
- Les tableaux de bord sont destinés à la démonstration et au développement, pas à l'exploitation d'une production.
- Une fois le profil démarré, Prometheus et Grafana consomment des ressources jusqu'à leur arrêt.

Pour les commandes de démarrage, d'accès et d'arrêt, consulter [le guide Codespaces](15-demarrage-codespaces-et-authentification.md).
