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

Les vues ci-dessous séparent les flux actuellement observés dans Codespaces de l'architecture cible. Le laboratoire K3d réutilise désormais le Traefik fourni par K3s comme point de routage unique pour la boutique, l'API et le realm OIDC applicatif. Dans Codespaces, GitHub termine TLS avant le port-forward HTTP vers Traefik ; le profil `deploy/k8s/overlays/edge-production` décrit la terminaison TLS directe Traefik pour une cible auto-hébergée avec domaine et certificat réels. Cette configuration edge ne rend pas à elle seule les services de développement prêts pour la production. La PKI interne et le mTLS restent facultatifs et ne seront ajoutés que si un besoin précis le justifie. La première pile Prometheus/Grafana est également disponible via le profil Compose optionnel `observability`.

### 1. État actuel dans Codespaces

```mermaid
flowchart LR
    browser["🌐 Navigateur"] -->|"HTTPS public · TLS GitHub"| forward["☁️ Codespaces · port privé 18765"]
    forward -->|"HTTP local · port 80"| traefik["🔐 Traefik K3s · entrypoint web"]
    traefik -->|"/"| react["🛍️ React · build statique K3d"]
    traefik -->|"/api · stripPrefix"| api["🛡️ FastAPI"]
    traefik -->|"/realms/pme et /resources"| keycloak["🪪 Keycloak · realm pme"]
    api -->|"JWKS · HTTP interne"| keycloak
    api -->|"PostgreSQL · pas de TLS explicite"| db[("🗄️ PostgreSQL")]
    api -.->|"Métriques par Pod · Service headless + DNS-SD"| prometheus["📈 Prometheus"]
    db -.->|"postgres_exporter"| prometheus
    keycloak -.->|"Management /metrics · réseau interne"| prometheus
    prometheus --> grafana["📊 Grafana · port privé 3000"]
    private["Ports de diagnostic privés : 8000 · 8081 · 3000 · 9090"] -.-> keycloak
    compose["5173 · Vite direct / Compose uniquement"] -.-> frontend
    classDef client fill:#EAF3FF,stroke:#3B82F6,color:#1E3A8A;
    classDef edge fill:#FFF7E6,stroke:#D97706,color:#78350F;
    classDef app fill:#EAF7F0,stroke:#299764,color:#14532D;
    classDef data fill:#F4EEFF,stroke:#8B5CF6,color:#4C1D95;
    classDef monitoring fill:#EAF3FF,stroke:#3B82F6,color:#1E3A8A;
    class browser client;
    class traefik edge;
    class forward,react,keycloak,api app;
    class db data;
    class prometheus,grafana,private monitoring;
```

Le job Prometheus `fastapi` découvre désormais chaque réplique API via le Service headless `api-headless`, comme le job Kafka découvre chaque consommateur via `order-audit-consumer-headless`. Les compteurs de processus sont ainsi agrégés sans dépendre de la répartition aléatoire du Service ClusterIP.

### 2. Cible HTTPS public et réseau interne Compose

```mermaid
flowchart LR
    browser["🌐 Navigateur du client<br/>Certificat reconnu"] -->|"HTTPS · TLS public"| proxy["🔐 Reverse proxy<br/>Caddy / Traefik"]
    proxy -->|"/ · interface web"| react["🛍️ React"]
    proxy -->|"/auth · OIDC"| keycloak["🪪 Keycloak"]
    proxy -->|"/api · routage"| api["🛡️ API FastAPI"]
    browser <-->|"Redirection et session OIDC"| keycloak
    api -->|"JWKS · TLS vérifié"| keycloak
    api <-->|"Connexion privée · TLS selon besoin"| db[("🗄️ PostgreSQL")]
    classDef client fill:#EAF3FF,stroke:#3B82F6,color:#1E3A8A;
    classDef edge fill:#FFF7E6,stroke:#D97706,color:#78350F;
    classDef app fill:#EAF7F0,stroke:#299764,color:#14532D;
    classDef data fill:#F4EEFF,stroke:#8B5CF6,color:#4C1D95;
    class browser client;
    class proxy edge;
    class react,keycloak,api app;
    class db data;
```

**Lecture du schéma :** le certificat public protège le trajet navigateur–reverse proxy. Les communications entre conteneurs restent sur des réseaux privés Compose. TLS avec vérification du certificat serveur pourra être configuré pour PostgreSQL/Keycloak si l'hébergeur ou le modèle de menace le demande. Le mTLS client n'est pas une exigence de la V1.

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

## 2. État constaté dans le dépôt au 6 décembre 2026

### 2.1 Accès navigateur dans Codespaces

Le port `18765` (modifiable par `PME_EDGE_PORT`) est l'unique point d'entrée navigateur du laboratoire K3d ; il reste en visibilité `Private` et transfère vers Traefik. La boutique, l'API et Keycloak partagent cet hôte afin que l'origine de la page, les redirections OIDC et le fournisseur d'identité restent cohérents. Le port `5173` est conservé pour le workflow Compose/Vite direct, mais n'est pas exposé par le port-forward K3d. Les ports 8000 (FastAPI direct), 8081 (Keycloak privé), 3000 (Grafana) et 9090 (Prometheus) restent des accès de diagnostic privés.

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

Le dépôt fournit désormais une supervision locale optionnelle : Prometheus collecte les métriques HTTP FastAPI, les métriques PostgreSQL via `postgres_exporter` et les métriques Keycloak sur son interface de management interne. Grafana charge automatiquement un tableau de bord PME. Les services de supervision restent arrêtés par défaut et ne sont pas nécessaires pour lancer la boutique. Le profil K3d n'émet pas son propre certificat dans Codespaces : le TLS public est terminé par GitHub avant Traefik. La variante auto-hébergée `edge-production` configure l'entrypoint Traefik `websecure` et attend un Secret TLS fourni par l'exploitant ; elle ne provisionne pas le certificat ni son renouvellement. Le dépôt ne fournit toujours pas de PKI interne ni de certificats clients pour mTLS.

Keycloak fonctionne avec start-dev et une base H2 locale. Dans le laboratoire K3d, le bootstrap calcule l'origine HTTPS du point d'entrée Traefik `18765` à partir des variables Codespaces et provisionne les URI exactes du client `pme-web` pour cette origine, le callback `silent-check-sso.html` et la documentation API. Le frontend K3d est un build React statique servi par le serveur Node minimal construit depuis `frontend/Dockerfile.k8s` ; Vite n'est pas lancé dans le cluster. Ses redirections login/logout lisent `FRONTEND_PUBLIC_URL` depuis `/runtime-config.js`, sans déduire une autre origine depuis le port direct `5173`. Le workflow Compose conserve son serveur Vite direct sur `5173`. Ces choix sont destinés au laboratoire et ne constituent pas une configuration de production complète.


### 2.4 Entrée publique Traefik dans le laboratoire K3d

Le cluster K3d s'appuie sur le contrôleur Traefik empaqueté avec K3s. Le port local `18765` par défaut (configurable avec `PME_EDGE_PORT`) transfère le Service Traefik ; Codespaces termine le TLS public puis transmet le trafic à l'entrypoint HTTP `web`. L'Ingress route `/` vers le build React statique du frontend, `/api` vers FastAPI (avec retrait du préfixe) et `/realms/pme` ainsi que `/resources` vers Keycloak. Un Ingress distinct et exact publie seulement `/silent-check-sso.html` avec `X-Frame-Options: SAMEORIGIN` et une CSP minimale (`default-src 'none'`, script inline, `frame-ancestors 'self'`) pour le retour de l'iframe OIDC ; les autres pages gardent `DENY`. La console Keycloak et ses routes `/admin` ne sont pas déclarées dans l'Ingress public. Les ports de diagnostic et de supervision demeurent privés.

Le profil `deploy/k8s/overlays/edge-production` présente la variante auto-hébergée : entrypoint `websecure`, Secret TLS `pme-edge-tls` et redirection HTTP vers HTTPS. Il exige un DNS et un certificat adaptés ; il ne modifie pas à lui seul les autres composants encore configurés pour le laboratoire. Voir [docs/38-traefik-entree-publique.md](38-traefik-entree-publique.md) pour les prérequis, les règles de routage et la recette de sécurité.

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

### 4.1 Décision de périmètre

Le mTLS ajoute une identité cryptographique au niveau TLS pour les deux extrémités d'un flux. Il ne remplace ni les rôles Keycloak, ni les autorisations métier, ni la validation de l'audience OIDC.

Pour le prototype actuel, le trafic interne circule dans le réseau privé Docker Compose sur une seule machine : un mTLS systématique apporterait une complexité de certificats, de rotation et de diagnostic sans besoin démontré. Il n'est donc pas requis.

Le navigateur des clients n'a pas vocation à recevoir un certificat client individuel. Le parcours de connexion reste fondé sur OpenID Connect et les rôles applicatifs.

### 4.2 TLS serveur pour les flux techniques

Si la future cible d'hébergement ou sa politique de sécurité l'exige, les connexions API–PostgreSQL et API–Keycloak pourront utiliser TLS avec vérification de la chaîne de confiance et du nom du serveur.

Le mTLS client ne sera envisagé que si un besoin précis le justifie : communications inter-hôtes sur un réseau non maîtrisé, exigence de sécurité du client, ou contrainte réglementaire. Il faudra alors prouver qu'un certificat client valide est accepté et qu'un certificat absent ou non approuvé est refusé.

**API vers Keycloak**

Les appels serveur-à-serveur vers Keycloak devront utiliser TLS avec vérification du certificat serveur lorsqu'une terminaison TLS interne sera mise en place. Le fait de consulter un document JWKS ne justifie pas à lui seul d'imposer mTLS à toutes les routes OIDC. Un éventuel mTLS côté Keycloak devra être évalué en fonction du point de terminaison et du mécanisme de client réellement utilisé.

### 4.3 PKI interne : uniquement si le besoin apparaît

Aucune CA privée n'est à créer pour le prototype courant. Si une future architecture requiert du mTLS, une PKI dédiée devra prévoir des SAN exacts, des usages serveur/client adaptés, des durées de validité limitées, la rotation et la révocation. Les clés privées resteront hors de Git et hors des images. Une CA de production devra être gérée par un service adapté à l'hébergeur, jamais par un fichier commité dans le dépôt.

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

### TLS PostgreSQL (si activé)
- vérifier la chaîne de confiance et le SAN du certificat serveur ;
- vérifier le refus d'un certificat serveur non approuvé ;
- vérifier la rotation du certificat serveur sans interruption non maîtrisée.

Les tests de certificat client mTLS ne seront ajoutés que si une décision d'architecture les rend nécessaires.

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
4. **mTLS/PKI interne** : hors périmètre initial ; réévaluer uniquement si une exigence ou le modèle de menace le justifie.
5. **Exploitation** : sauvegardes/restaurations, gestion des secrets, procédures de diagnostic et notifications utiles.

Chaque étape fera l'objet d'une branche dédiée créée depuis develop, d'une documentation, de tests et d'une Pull Request vers develop. Aucune configuration de production ne sera prétendue opérationnelle tant que la cible d'hébergement et le domaine ne seront pas confirmés et testés.

## 8. Références du projet

- [Configuration Docker Compose](../compose.yaml)
- [Dev Container et ports Codespaces](../.devcontainer/devcontainer.json)
- [Authentification Keycloak et OpenID Connect](13-authentification-keycloak-oidc.md)
- [Sécurité CI et chaîne d'approvisionnement](14-securite-ci-supply-chain.md)
- [Flux Git et environnements](05-flux-git-et-environnements.md)
