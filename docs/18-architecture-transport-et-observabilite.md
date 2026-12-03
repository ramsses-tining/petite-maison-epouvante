# Architecture de transport sécurisé et de supervision

## 1. Objectif et périmètre

Ce document décrit la cible technique pour sécuriser les communications et superviser la plateforme. Il distingue le développement dans GitHub Codespaces, un éventuel environnement de démonstration hébergé et une future production.

Les objectifs sont :
- chiffrer les échanges entre le navigateur et le point d'entrée public ;
- authentifier les services techniques qui communiquent entre eux lorsque le risque le justifie ;
- gérer les certificats, les clés privées, leur renouvellement et leur révocation sans les versionner ;
- suivre la disponibilité et les performances de l'API, de PostgreSQL, de Keycloak et des conteneurs ;
- conserver des configurations reproductibles, avec des versions d'images et des digests explicites.

Cette architecture ne transforme pas le prototype en plateforme prête pour des clients réels. La mise en production nécessitera également une cible d'hébergement, un domaine, des sauvegardes, une gestion opérationnelle des secrets et une procédure de réponse aux incidents.

## Schémas d'architecture — actuel et cible

Les vues ci-dessous séparent les flux actuellement observés dans Codespaces de l'architecture cible. Caddy/Traefik et la PKI/mTLS restent des éléments de conception. La première pile Prometheus/Grafana est désormais implémentée dans un profil Compose optionnel `observability`.

### 1. État actuel dans Codespaces

```mermaid
flowchart LR
    browser["🌐 Navigateur"] -->|"HTTPS public · TLS GitHub"| forward["☁️ Transfert de ports Codespaces"]
    forward -->|"Port 5173"| react["🛍️ React / Vite"]
    forward -->|"Port 8081"| keycloak["🪪 Keycloak"]
    react -->|"/api · HTTP interne"| api["🛡️ FastAPI"]
    api -->|"JWKS · HTTP interne"| keycloak
    api -->|"PostgreSQL · pas de TLS explicite"| db[("🗄️ PostgreSQL")]
    api -.->|"Profil optionnel : /metrics"| prometheus["📈 Prometheus"]
    db -.->|"postgres_exporter"| prometheus
    keycloak -.->|"Management /metrics · réseau interne"| prometheus
    prometheus --> grafana["📊 Grafana · port privé 3000"]
    classDef client fill:#EAF3FF,stroke:#3B82F6,color:#1E3A8A;
    classDef app fill:#EAF7F0,stroke:#299764,color:#14532D;
    classDef data fill:#F4EEFF,stroke:#8B5CF6,color:#4C1D95;
    classDef monitoring fill:#EAF3FF,stroke:#3B82F6,color:#1E3A8A;
    class browser client;
    class forward,react,keycloak,api app;
    class db data;
    class prometheus,grafana monitoring;
```

### 2. Cible HTTPS public et mTLS interne

```mermaid
flowchart LR
    browser["🌐 Navigateur du client<br/>Certificat reconnu"] -->|"HTTPS · TLS public"| proxy["🔐 Reverse proxy<br/>Caddy / Traefik"]
    proxy -->|"/ · interface web"| react["🛍️ React"]
    proxy -->|"/auth · OIDC"| keycloak["🪪 Keycloak"]
    proxy -->|"/api · routage"| api["🛡️ API FastAPI"]
    browser <-->|"Redirection et session OIDC"| keycloak
    api -->|"JWKS · TLS vérifié"| keycloak
    api <-->|"mTLS · certificat serveur + client"| db[("🗄️ PostgreSQL")]
    classDef client fill:#EAF3FF,stroke:#3B82F6,color:#1E3A8A;
    classDef edge fill:#FFF7E6,stroke:#D97706,color:#78350F;
    classDef app fill:#EAF7F0,stroke:#299764,color:#14532D;
    classDef data fill:#F4EEFF,stroke:#8B5CF6,color:#4C1D95;
    class browser client;
    class proxy edge;
    class react,keycloak,api app;
    class db data;
```

**Lecture du schéma :** le certificat public protège le trajet navigateur–reverse proxy. Le mTLS est réservé au flux technique API–PostgreSQL ; le navigateur n'a pas de certificat client individuel. L'API vérifie aussi le certificat TLS de Keycloak lors de la récupération des JWKS.

### 3. Cible de supervision

```mermaid
flowchart LR
    api["🛡️ FastAPI<br/>Métriques applicatives"] --> prometheus["📈 Prometheus"]
    pgexporter["🐘 postgres_exporter"] -->|"Métriques DB"| prometheus
    db[("🗄️ PostgreSQL")] --> pgexporter
    keycloak["🪪 Keycloak<br/>Métriques activées"] --> prometheus
    cadvisor["🐳 cAdvisor<br/>Ressources conteneurs"] --> prometheus
    prometheus --> grafana["📊 Grafana<br/>Tableaux de bord"]
    prometheus --> alerts["🚨 Règles d'alerte"]
    classDef app fill:#EAF7F0,stroke:#299764,color:#14532D;
    classDef monitor fill:#EAF3FF,stroke:#3B82F6,color:#1E3A8A;
    classDef data fill:#F4EEFF,stroke:#8B5CF6,color:#4C1D95;
    class api,keycloak,cadvisor,pgexporter app;
    class prometheus,grafana,alerts monitor;
    class db data;
```

La supervision sera activable via un profil Compose dédié. Prometheus et Grafana resteront privés ; aucun port de tableau de bord ne sera exposé publiquement par défaut.

## 2. État constaté dans le dépôt au 3 décembre 2026

### 2.1 Accès navigateur dans Codespaces

Les ports 5173 (React), 8000 (FastAPI) et 8081 (Keycloak) sont transférés automatiquement par le Dev Container et configurés en visibilité private. Les ports 3000 (Grafana) et 9090 (Prometheus) sont également déclarés privés ; les services correspondants ne démarrent que lorsque le profil Compose `observability` est activé.

Lorsque l'utilisateur ouvre l'URL HTTPS fournie par Codespaces, la connexion publique entre son navigateur et l'infrastructure de transfert GitHub est protégée par TLS. Le certificat présenté au navigateur est celui du service de transfert GitHub, et non un certificat autosigné créé par le dépôt.

Cela ne signifie pas que chaque liaison interne du Codespace ou de Docker utilise TLS.

### 2.2 Communications entre services

Dans le Compose actuel :
- le navigateur contacte Keycloak via l'URL publique configurée pour le port 8081 ;
- le frontend relaie /api vers http://api:8000 ;
- l'API récupère les clés JWKS via http://keycloak:8080 ;
- l'API se connecte à PostgreSQL sur db:5432 avec le protocole PostgreSQL, sans configuration TLS explicite dans le projet ;
- les ports hôte de la boutique, de l'API, de Keycloak et de PostgreSQL sont liés à 127.0.0.1.

Les services partagent actuellement le réseau par défaut de Compose. La segmentation réseau et l'authentification mutuelle des services ne sont pas encore configurées.

### 2.3 Certificats et supervision

Le dépôt fournit désormais une supervision locale optionnelle : Prometheus collecte les métriques HTTP FastAPI, les métriques PostgreSQL via `postgres_exporter` et les métriques Keycloak sur son interface de management interne. Grafana charge automatiquement un tableau de bord PME. Les services de supervision restent arrêtés par défaut et ne sont pas nécessaires pour lancer la boutique. En revanche, le dépôt ne fournit toujours pas de PKI interne, de certificats clients pour mTLS ni de reverse proxy TLS géré par le projet.

Keycloak fonctionne avec start-dev et une base H2 locale. Dans Codespaces, le script de démarrage calcule le hostname HTTPS du port 8081 à partir des variables officielles de l'environnement ; un service ponctuel met ensuite à jour les redirections exactes du client pme-web pour les ports 5173 et 8000, y compris si le realm existait déjà dans le volume H2. Le frontend reste servi par le serveur de développement Vite. Ces choix sont destinés au développement et ne constituent pas une configuration de production.

## 3. Modèle de confiance HTTPS

### 3.1 Codespaces

Pour le développement distant, conserver l'HTTPS fourni par les URL de ports Codespaces. Les ports doivent rester privés. Il n'est pas nécessaire d'ajouter un certificat autosigné au navigateur pour bénéficier de cette terminaison TLS publique.

Les liaisons internes restent un sujet distinct : elles doivent être considérées comme des communications de réseau privé, pas comme des flux automatiquement chiffrés de bout en bout.

### 3.2 Développement local

Le développement local peut continuer à utiliser HTTP sur la boucle locale lorsque cela ne présente pas de risque d'exposition au réseau.

Lorsqu'un test nécessite explicitement HTTPS sur localhost, une autorité de certification locale dédiée (par exemple avec mkcert) peut émettre un certificat de développement. Le certificat racine doit être installé dans le magasin de confiance de la machine de développement pour que le navigateur le reconnaisse.

La clé privée de cette autorité locale ne doit jamais être committée, copiée dans une image ou partagée avec les membres du projet. Elle ne doit pas servir pour une URL publique.

Un simple certificat autosigné non approuvé par le navigateur provoque un avertissement et ne doit pas être présenté comme une solution de confiance pour les utilisateurs.

### 3.3 Démonstration hébergée et production

Une URL publique HTTPS reconnue nécessite :
1. un nom de domaine contrôlé par le projet ;
2. un enregistrement DNS dirigé vers le point d'entrée hébergé ;
3. une validation du domaine par une autorité publique ;
4. un certificat contenant le nom DNS exact dans ses SAN ;
5. le renouvellement automatique avant l'expiration.

Le point d'entrée sera un reverse proxy dédié (Caddy ou Traefik, choix à confirmer lors de l'implémentation). Il terminera TLS et transmettra les requêtes vers les services internes. Un certificat ACME/Let's Encrypt ou un certificat géré par l'hébergeur sera utilisé selon les contraintes de la cible.

Le domaine et l'hébergement ne sont pas encore définis. Il serait donc prématuré de générer ou de promettre un certificat public maintenant : aucun certificat public valide ne peut être émis sans contrôle du domaine et validation du challenge correspondant.

Une fois le HTTPS public validé, la configuration pourra ajouter HSTS avec une politique progressive. Les redirections HTTP vers HTTPS, les cookies, les URL de callback OIDC et les URL post-déconnexion devront être vérifiés ensemble.

## 4. PKI interne et mTLS

### 4.1 Règle de conception

Le mTLS ne sera pas appliqué indistinctement à tous les composants. Il est utile lorsque les deux extrémités d'un flux technique doivent prouver leur identité au niveau TLS.

Il ne remplace ni les rôles Keycloak, ni les autorisations métier, ni la validation de l'audience OIDC. Il s'ajoute à ces contrôles.

Le navigateur des clients n'a pas vocation à recevoir un certificat client individuel : cela compliquerait l'accès à la boutique et ne correspond pas au parcours d'authentification prévu.

### 4.2 Flux à sécuriser en priorité

**API vers PostgreSQL**

Le cas d'usage le plus pertinent pour un mTLS de démonstration est la connexion de l'API à PostgreSQL :
- PostgreSQL présente un certificat serveur dont le SAN correspond au nom de service Docker db ;
- l'API vérifie la chaîne de confiance et le nom du serveur avec sslmode=verify-full ;
- l'API présente son propre certificat client ;
- PostgreSQL exige un certificat client signé par la CA interne sur la règle hostssl utilisée par l'application.

Le test doit prouver qu'une connexion valide fonctionne et qu'une connexion sans certificat client ou avec un certificat non approuvé est refusée.

**API vers Keycloak**

Les appels serveur-à-serveur vers Keycloak devront utiliser TLS avec vérification du certificat serveur lorsqu'une terminaison TLS interne sera mise en place. Le fait de consulter un document JWKS ne justifie pas à lui seul d'imposer mTLS à toutes les routes OIDC. Un éventuel mTLS côté Keycloak devra être évalué en fonction du point de terminaison et du mécanisme de client réellement utilisé.

### 4.3 Autorité de certification interne

Une CA privée de développement sera distincte de toute CA de production. Elle émettra des certificats individuels pour les services, avec :
- des SAN correspondant aux noms DNS internes réellement utilisés ;
- les usages serveur et/ou client adaptés ;
- une durée de validité limitée ;
- une procédure de renouvellement et de rotation ;
- une procédure de révocation ou de remplacement en cas de compromission.

Les clés privées ne seront ni stockées dans Git, ni intégrées dans les images. Elles seront montées à l'exécution via des fichiers locaux ignorés par Git ou des secrets fournis par la plateforme d'hébergement. Les permissions de lecture seront limitées au compte du service concerné.

La CA de production et ses clés de signature ne seront jamais stockées dans le dépôt. La gestion de cette CA devra être confiée à un service de secrets/PKI adapté à l'hébergement retenu.

### 4.4 Segmentation réseau

Le Compose cible séparera au minimum :
- le réseau d'entrée, accessible au reverse proxy et au frontend ;
- le réseau applicatif, entre le proxy et l'API ;
- le réseau de données, entre l'API et PostgreSQL ;
- les accès nécessaires à Keycloak, limités aux composants qui en ont besoin.

PostgreSQL ne sera pas directement publié sur une interface réseau publique. Les ports d'administration et de supervision resteront privés.

## 5. Supervision et observabilité

### 5.1 Première pile locale implémentée

La pile est disponible à la demande via le profil Compose `observability`. Sans ce profil, aucun conteneur Prometheus, Grafana ou exporter n'est démarré.

| Composant | Version épinglée | Rôle |
|---|---|---|
| Prometheus | `v3.17.0-rc.0-distroless` (préversion temporaire) | Collecte et règles d'alerte |
| Grafana PME | `13.3.2-pme.1` (base distroless officielle, sans plugins tiers embarqués) | Tableau de bord provisionné |
| postgres_exporter | `v0.21.1` | Métriques PostgreSQL |
| Instrumentator FastAPI | `8.1.0` | Métriques HTTP de l'API |
| Client Prometheus Python | `0.26.0` | Exposition des métriques |

Les trois images de conteneur sont épinglées par SHA-256 dans `compose.yaml`. Prometheus utilise temporairement la préversion `v3.17.0-rc.0-distroless` afin d'intégrer le correctif de `golang.org/x/net` absent de la stable 3.16.0 ; repasser sur une version stable corrigée dès que la 3.17.0 finale est publiée. Grafana utilise une image personnalisée `13.3.2-pme.1` construite depuis la base officielle distroless 13.3.2, en retirant les plugins tiers optionnels non utilisés (Tempo, Loki et autres). Le serveur Grafana, ses ressources cœur et les panneaux natifs restent présents. L'image finale ne contient pas de shell ; le contrôle du mot de passe administrateur est effectué par un service BusyBox séparé. Le compte PostgreSQL `pme_exporter` est créé par un service d'initialisation ponctuel et reçoit le rôle `pg_monitor`. Il ne réutilise pas les identifiants applicatifs pour la collecte.

| Composant | Rôle |
|---|---|
| Prometheus | Collecter les métriques et évaluer les règles d'alerte |
| Grafana | Afficher les tableaux de bord |
| postgres_exporter | Exposer les métriques de PostgreSQL |
| Métriques FastAPI | Suivre les requêtes, statuts HTTP et latences |
| Métriques Keycloak | Suivre la santé et les indicateurs disponibles du serveur d'identité |
| Exporter de conteneurs | Suivre CPU, mémoire et redémarrages des conteneurs |

Les versions et les digests des images seront déterminés au moment de l'implémentation et enregistrés dans Compose et les contrôles de pinning. Aucun tag flottant latest ne sera utilisé.



Une exception Trivy très ciblée subsiste pour `CVE-2026-137181`, lié à OpenFGA 1.18.3 embarqué dans Grafana 13.3.2. Le feature toggle Zanzana est forcé à `false` et son cache de vérification est désactivé. Cette décision de mitigation est documentée avec expiration au 2 janvier 2027 dans `.trivyignore.yaml` ; le finding reste présent dans le rapport SARIF. Cette exception devra être supprimée dès que l'image Grafana embarquera OpenFGA 1.23.0 ou ultérieur, et avant toute activation de Zanzana.

### 5.2 Indicateurs applicatifs

Le tableau de bord API suivra au minimum :
- le nombre de requêtes par route et méthode ;
- la répartition des statuts HTTP, notamment 4xx et 5xx ;
- les latences p50, p95 et p99 ;
- les erreurs et indisponibilités de dépendances ;
- le temps de réponse de PostgreSQL.

Les métriques ne doivent pas contenir d'identifiant utilisateur, d'adresse e-mail, de jeton, de SKU arbitraire ou de valeur issue d'une saisie libre comme label Prometheus. Cela évite de collecter des données personnelles et de créer une cardinalité incontrôlée.

PostgreSQL est suivi via `postgres_exporter` avec le compte `pme_exporter` limité à `pg_monitor`. Keycloak expose ses métriques sur le port de management 9000, uniquement sur le réseau Docker ; ce port n'est pas publié sur l'hôte. Les labels de l'API utilisent les routes normalisées et ne contiennent ni identité client, ni jeton, ni SKU.

### 5.3 Tableaux de bord et alertes

Le tableau de bord provisionné **PME - Vue générale** présente les cibles disponibles, le débit HTTP, la part de réponses 5xx, la latence p95, les connexions PostgreSQL et les états de PostgreSQL/Keycloak. Les règles Prometheus détectent une cible indisponible et un taux d'erreurs API soutenu. Les premiers tableaux de bord couvrent :
1. **Vue globale** : disponibilité des services, erreurs et latence ;
2. **API** : volume, taux d'erreurs, temps de réponse et route en difficulté ;
3. **PostgreSQL** : connexions, transactions, verrous, taille et ressources ;
4. **Keycloak** : disponibilité et métriques activées ;
5. **Conteneurs** : CPU, mémoire, redémarrages et état des healthchecks.

Les premières alertes porteront sur l'indisponibilité d'un service, un taux d'erreurs soutenu, une latence anormale, une base inaccessible et une saturation de ressources.

Les seuils définitifs seront fixés après observation d'un scénario nominal. Ils ne seront pas choisis au hasard avant de disposer d'une mesure de référence.

### 5.4 Journaux

Les logs doivent rester exploitables, avec date, niveau, composant et identifiant de corrélation lorsque c'est utile. Ils ne doivent pas contenir de mot de passe, de jeton Bearer, de clé privée, ni de données personnelles inutiles.

Une agrégation centralisée des journaux pourra être étudiée après la première pile métriques/tableaux de bord. Elle ne sera pas ajoutée dès le départ si elle rend la démonstration trop lourde.

Prometheus (9090) et Grafana (3000) sont liés à `127.0.0.1` dans Compose et transférés en visibilité Private dans Codespaces. Grafana exige un mot de passe administrateur local ; l'accès anonyme et l'inscription publique sont désactivés. Aucun port d'exporter ni le port de management Keycloak 9000 n'est publié. Aucun Alertmanager ni canal de notification externe n'est encore configuré : les règles sont visibles dans Prometheus, mais ne déclenchent pas d'e-mail ou de notification.

## 6. Tests de sécurité et d'exploitation attendus

### TLS public
- vérifier le nom DNS dans les SAN ;
- vérifier la chaîne de confiance depuis un navigateur standard ;
- vérifier les dates d'émission et d'expiration ;
- vérifier le renouvellement avant expiration ;
- vérifier la redirection HTTP vers HTTPS et les callbacks Keycloak.

### mTLS PostgreSQL
- vérifier la connexion depuis l'API avec le certificat client valide ;
- vérifier la validation du certificat serveur et du SAN ;
- vérifier le refus d'une connexion sans certificat client ;
- vérifier le refus d'un certificat signé par une CA différente ;
- vérifier le renouvellement sans publier les clés privées dans les logs.

### Supervision
- vérifier que chaque cible Prometheus attendue est UP ;
- vérifier que les métriques API et PostgreSQL évoluent avec les requêtes de test ;
- vérifier que les tableaux de bord se chargent avec les données de démonstration ;
- déclencher une indisponibilité contrôlée pour valider les alertes ;
- vérifier que les ports et interfaces de supervision ne sont pas publics par défaut.

Ces contrôles seront intégrés progressivement dans les smoke tests et les contrôles de sécurité.

## 7. Ordre de réalisation

1. **Supervision locale V1 : réalisée** : profil Compose observability, Prometheus, Grafana, postgres_exporter et métriques API/Keycloak.
2. **Compléments d'observabilité** : rétention et tableaux de bord après premiers scénarios, puis Alertmanager si des notifications sont nécessaires.
3. **TLS public** : reverse proxy, domaine réel et certificat de confiance publique pour un environnement hébergé.
4. **PKI interne et mTLS** : commencer par API–PostgreSQL, puis étendre uniquement aux flux justifiés.
5. **Exploitation** : renouvellement, rotation, sauvegardes et procédures de diagnostic.

Chaque étape fera l'objet d'une branche dédiée créée depuis develop, d'une documentation, de tests et d'une Pull Request vers develop. Aucune configuration de production ne sera prétendue opérationnelle tant que la cible d'hébergement et le domaine ne seront pas confirmés et testés.

## 8. Références du projet

- [Configuration Docker Compose](../compose.yaml)
- [Dev Container et ports Codespaces](../.devcontainer/devcontainer.json)
- [Authentification Keycloak et OpenID Connect](13-authentification-keycloak-oidc.md)
- [Sécurité CI et chaîne d'approvisionnement](14-securite-ci-supply-chain.md)
- [Flux Git et environnements](05-flux-git-et-environnements.md)
