# Déploiement de développement, démarrage et diagnostic

Ce document décrit comment le dépôt **La Petite Maison de l'Épouvante** est construit et démarré dans GitHub Codespaces, ce que fait exactement `scripts/dev-up.sh`, comment vérifier chaque service et comment diagnostiquer l'erreur Keycloak `Invalid origin`. La publication des versions dans GHCR est documentée séparément dans [docs/23-cicd-et-publication-ghcr.md](23-cicd-et-publication-ghcr.md).

> **Périmètre actuel :** le démarrage décrit ici est un environnement de développement/démonstration avec Docker Compose et Codespaces. Une première étape CD publie désormais les images versionnées dans GHCR, mais aucun déploiement automatique sur serveur ou cluster n'est encore configuré. Le script `dev-up.sh` ne doit pas être utilisé comme procédure de mise en production.

## 1. Architecture démarrée

| Composant | Port | Rôle |
|---|---:|---|
| Frontend Compose / Vite | 5173 | Boutique, catalogue et parcours client en développement |
| API FastAPI | 8000 | API métier, authentification JWT et Swagger sur `/docs` |
| Keycloak 26.8.2 | 8081 | Fournisseur OpenID Connect et console d'administration |
| PostgreSQL 18.7 | 5432 | Données métier |
| Grafana 13.3.2 | 3000 | Tableau de bord de supervision |
| Prometheus | 9090 | Collecte des métriques |
| PostgreSQL Exporter | 9187 (interne) | Métriques PostgreSQL |

Les ports transférés par Codespaces sont déclarés **Private** dans `.devcontainer/devcontainer.json`. Ils ne doivent pas être rendus publics pour ce projet.

### HTTPS et certificat dans Codespaces

Les URL `https://…app.github.dev` utilisent le proxy de transfert HTTPS géré par GitHub. La terminaison TLS et le certificat présenté au navigateur sont gérés par l'infrastructure Codespaces ; le projet ne génère, ne renouvelle ni ne monte de certificat TLS. `scripts/dev-up.sh` calcule les URL publiques HTTPS nécessaires à OIDC et au frontend. Les échanges entre conteneurs restent sur le réseau Docker privé. Pour un hébergement autonome futur, la terminaison TLS devra être définie séparément (domaine, reverse proxy et certificat adaptés).

### Dépendances et ordre de démarrage

Le démarrage est orchestré par Compose. Le provisionnement des droits de fichiers du volume Keycloak précède Keycloak. Le service ponctuel `keycloak-client-config` attend Keycloak, puis configure les clients OIDC. L'API attend PostgreSQL et la fin réussie du provisionnement Keycloak. Le frontend attend que l'API soit saine. Le profil `observability` ajoute Prometheus, Grafana et PostgreSQL Exporter.

## 2. Préparer ou reconstruire le Dev Container

1. Ouvrir le dépôt GitHub et choisir `develop`.
2. Cliquer sur **Code → Codespaces → Create codespace on develop**.
3. Attendre la fin de la construction du Dev Container.
4. Si la configuration `.devcontainer` a changé dans un Codespace existant, ouvrir la palette de commandes et choisir **Codespaces: Rebuild Container**.

La configuration actuelle fixe les versions de la Feature Docker-in-Docker, de Docker Engine/Moby, de Buildx et de Docker Compose. Les références et sommes de contrôle sont vérifiées par le lockfile Dev Container et `scripts/check_image_pins.py`. Ne remplace pas ces versions par `latest`.

Depuis le terminal du dépôt :

```bash
cd /workspaces/petite-maison-epouvante
python --version
docker --version
docker compose version
```

Docker Compose doit afficher la version `v2.40.3`.

## 3. Ce que fait `scripts/dev-up.sh`

Lancer le script depuis la racine du dépôt :

```bash
bash scripts/dev-up.sh
```

Le script réalise les opérations suivantes, dans cet ordre :

1. Vérifie que Python 3 est disponible.
2. Crée `.env` depuis `.env.example` s'il n'existe pas, puis applique les permissions `600`.
3. Génère les secrets manquants de PostgreSQL, Keycloak, PostgreSQL Exporter et Grafana avec le générateur cryptographique de Python. Les secrets déjà renseignés ne sont pas remplacés.
4. Détecte Codespaces grâce à `CODESPACES` ou `CODESPACE_NAME`.
5. Dans Codespaces, calcule les trois URL publiques HTTPS pour les ports 5173, 8000 et 8081, puis les enregistre dans `.env` :
   - `FRONTEND_PUBLIC_URL`
   - `API_PUBLIC_URL`
   - `KEYCLOAK_PUBLIC_URL`
6. Valide la configuration Compose avec `docker compose config --quiet`.
7. Démarre Keycloak.
8. Reconstruit et recrée systématiquement le service ponctuel `keycloak-client-config`. Celui-ci configure le client public `pme-web` (redirections exactes, Web Origins et PKCE S256) puis ajoute au client `security-admin-console` l'origine publique exacte et, uniquement dans Codespaces, l'origine de transfert locale exacte `http://localhost:8081`. Aucune origine globale `*` n'est ajoutée.
9. Attend la fin du conteneur de provisionnement. Si son état n'est pas `exited` avec le code de sortie `0`, le script affiche ses journaux et arrête le démarrage.
10. Démarre la pile, avec le profil `observability`.
11. Attend que le conteneur `api` passe à l'état `healthy` ; si l'API échoue ou ne devient pas saine dans le délai prévu, le script affiche les journaux de l'API et de PostgreSQL puis s'arrête.
12. Exécute `alembic upgrade head` dans le conteneur API pour appliquer uniquement les migrations manquantes.
13. Exécute `python -m app.seed_demo` pour créer les magasins, produits et stocks de démonstration absents. Le seed ne remet pas à zéro les quantités déjà modifiées.

Le script ne réinitialise pas les comptes ni les volumes existants. Le fichier `.env` est local et ne doit jamais être commité ou copié dans un ticket.

## 4. Initialisation automatique des données métier

L'initialisation fait maintenant partie de `scripts/dev-up.sh`. Le script attend que FastAPI soit `healthy`, applique les migrations Alembic, puis lance le seed idempotent. La boutique n'est donc considérée comme prête pour la démonstration qu'une fois ces opérations terminées.

Pour relancer manuellement ces opérations après une évolution du schéma ou du jeu de données :

```bash
docker compose exec -T api alembic upgrade head
docker compose exec -T api python -m app.seed_demo
```

Le seed ajoute les magasins, produits et lignes de stock absents. Il ne supprime pas les données et ne remet pas les quantités existantes à zéro.

## 5. Vérifier le démarrage

### État général

```bash
docker compose --profile observability ps
docker compose ps -a keycloak-client-config
```

L'API et le frontend doivent être `healthy`. PostgreSQL doit être `healthy`. Keycloak doit être `Up`. Le service ponctuel `keycloak-client-config` doit être terminé avec le code 0.

Pour contrôler ce dernier point :

```bash
container_id="$(docker compose ps --all --quiet keycloak-client-config | head -n 1)"
docker inspect --format 'status={{.State.Status}} exit={{.State.ExitCode}}' "$container_id"
```

### Journaux utiles

```bash
docker compose logs --tail=150 keycloak
docker compose logs --no-log-prefix keycloak-client-config
docker compose logs --tail=100 api
docker compose logs --tail=100 frontend
```

### Découverte OIDC

```bash
KEYCLOAK_URL="$(grep '^KEYCLOAK_PUBLIC_URL=' .env | cut -d= -f2-)"
curl -fsS "$KEYCLOAK_URL/realms/pme/.well-known/openid-configuration" \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["issuer"])'
```

L'issuer doit reprendre exactement le domaine public du port 8081 et finir par `/realms/pme`.

## 6. Accéder à l'application

Dans l'onglet **Ports** de Codespaces, ouvrir les ports privés :

- **5173** : boutique React du mode Compose/Vite direct ; pour le laboratoire K3d, utiliser exclusivement le port Traefik transféré 18765 ;
- **8081** : Keycloak et console d'administration ;
- **8000** : API FastAPI et Swagger (`/docs`) ;
- **3000** : Grafana ;
- **9090** : Prometheus.

La console Keycloak s'ouvre à l'adresse du port 8081 suivie de `/admin/`. Le compte administrateur appartient au realm `master`. Les comptes clients de la boutique appartiennent au realm `pme` et doivent porter le rôle `customer`.

## 7. Diagnostic de `Invalid origin` dans Keycloak

### Ce que signifie l'erreur

Keycloak 26.8 valide les requêtes OIDC portant un en-tête `Origin` contre les Web Origins configurées pour le client concerné. Si la valeur reçue ne correspond pas, le token endpoint peut répondre HTTP 403 avec `{"error":"Invalid origin"}` avant même de traiter le code OAuth.

La validation de la configuration du client par l'API d'administration ne suffit donc pas, à elle seule, à prouver que le navigateur et le serveur voient la même origine. Le passage par le proxy de Codespaces doit également être pris en compte.

Un comportement a été signalé dans le proxy de transfert Codespaces : l'en-tête `Origin` reçu par l'application peut être réécrit en une origine locale de type `http://localhost:PORT`, alors que `Host` et `Referer` restent sur le domaine `app.github.dev` ([discussion GitHub Community](https://github.com/orgs/community/discussions/147513)). Cette observation communautaire n'est pas une spécification contractuelle de GitHub, mais elle correspond au contraste observé ici entre le test direct et le test qui traverse le transfert. Le provisionneur ajoute donc, uniquement lorsque `CODESPACES=true`, l'origine précise `http://localhost:8081` au client `security-admin-console`, en conservant l'origine HTTPS publique. Aucun wildcard n'est utilisé.

La vérification OIDC déjà exécutée par la CI utilise `KEYCLOAK_PUBLIC_URL=http://localhost:8081` dans le réseau Docker local. Elle valide le fonctionnement du token endpoint et du client avec cette origine locale, mais elle ne traverse pas le tunnel HTTPS de Codespaces. Le script de diagnostic de ce guide complète ce contrôle en interrogeant l'URL transférée du port 8081.

**Important : le port 8081 reste privé.** GitHub Codespaces exige l'en-tête HTTP `X-Github-Token` pour qu'un client comme Python ou curl accède à un port transféré privé depuis son URL distante. Le Codespace fournit automatiquement la variable d'environnement `GITHUB_TOKEN`. Le script utilise cette variable uniquement dans l'en-tête requis, ne l'affiche jamais, ne l'enregistre pas et bloque les redirections afin de ne pas transmettre cet en-tête à un autre hôte. Il ne faut ni afficher `GITHUB_TOKEN`, ni rendre le port 8081 public. Voir la [documentation GitHub sur l'accès aux ports privés depuis les clients HTTP](https://docs.github.com/en/codespaces/developing-in-a-codespace/forwarding-ports-in-your-codespace#using-command-line-tools-and-rest-clients-to-access-ports).

Références Keycloak : [PR #48469](https://github.com/keycloak/keycloak/pull/48469) et [configuration du hostname/proxy](https://www.keycloak.org/server/hostname).

### Vérifier le token endpoint à travers le domaine public

Depuis le terminal du Codespace, exécuter :

```bash
python3 scripts/diagnose_keycloak_origin.py
```

Le script :
- lit `KEYCLOAK_PUBLIC_URL` depuis l'environnement ou `.env` ;
- dans Codespaces, vérifie que l'URL correspond au port 8081 du Codespace courant et utilise `GITHUB_TOKEN` dans l'en-tête `X-Github-Token` exigé par les ports privés ;
- ne montre, ne sauvegarde et ne transmet jamais ce jeton à une autre adresse ; les redirections HTTP sont volontairement bloquées ;
- vérifie l'issuer OIDC du realm `master` ;
- affiche le diagnostic hostname si celui-ci est temporairement activé ;
- envoie une requête au token endpoint avec le client `security-admin-console`, l'origine HTTPS calculée et un code d'autorisation fictif invalide ;
- n'utilise aucun mot de passe, cookie, jeton Keycloak ni vrai code OAuth.

Résultat attendu : **HTTP 400 / `invalid_grant`**. Cela signifie que Keycloak a accepté l'origine et a poursuivi jusqu'à la validation du code fictif.

Résultat en échec : **HTTP 403 / `Invalid origin`**. Cela signifie que l'origine envoyée par le test n'est pas acceptée par le token endpoint à travers le tunnel.

Une réponse HTML au lieu du JSON OIDC signale généralement que le point d'accès GitHub a renvoyé sa page d'authentification au lieu de transmettre la requête à Keycloak. Vérifie que le script tourne dans le Codespace, que `GITHUB_TOKEN` est présent dans son environnement et que tu utilises la dernière version du script. Le diagnostic affiche le statut HTTP et le type de contenu sans imprimer la page reçue.

### Activer temporairement le diagnostic du proxy

Keycloak possède une page `hostname-debug` désactivée par défaut. Pour l'activer uniquement pendant le diagnostic :

```bash
KEYCLOAK_HOSTNAME_DEBUG=true docker compose --profile observability up -d --force-recreate keycloak
python3 scripts/diagnose_keycloak_origin.py
```

Dans la sortie `hostname-debug`, vérifier les sections relatives à l'URL Frontend, Backend, Admin et aux en-têtes reçus. L'URL Frontend doit correspondre au domaine HTTPS exact du port 8081. Les en-têtes `X-Forwarded-Host`, `X-Forwarded-Proto` et `X-Forwarded-Port`, lorsqu'ils sont présents, doivent décrire le domaine public attendu.

Après le diagnostic, désactiver impérativement cette page :

```bash
KEYCLOAK_HOSTNAME_DEBUG=false docker compose --profile observability up -d --force-recreate keycloak
```

La configuration `KC_PROXY_HEADERS=xforwarded` n'est sûre que si le proxy en amont définit correctement les en-têtes `X-Forwarded-*`. Il ne faut pas assouplir les origines avec `*` pour masquer un décalage d'en-tête.

### Données navigateur à relever si l'erreur persiste

Dans une fenêtre privée ou un profil navigateur propre, avec les extensions désactivées :

1. Ouvrir les outils développeur → **Network**.
2. Cocher **Preserve log**, puis ouvrir la console Keycloak.
3. Filtrer sur `token` et sélectionner la requête **POST** vers `/realms/master/protocol/openid-connect/token` (pas la requête GET `auth`).
4. Relever uniquement :
   - Request URL, sans query string ;
   - Request Method et Status Code ;
   - la valeur de l'en-tête Request `Origin` ;
   - les en-têtes de réponse `Content-Type`, `Access-Control-Allow-Origin` et `Vary`, s'ils existent ;
   - le corps de réponse JSON contenant l'erreur.

Ne pas transmettre le corps du formulaire de la requête, le code OAuth, le `code_verifier`, `state`, `nonce`, `session_state`, les cookies, les jetons, l'en-tête `Authorization` ou un fichier HAR non expurgé.

Si un appel `OPTIONS` apparaît juste avant le POST, relever également son statut et les en-têtes `Origin`, `Access-Control-Allow-Origin` et `Access-Control-Allow-Headers` uniquement.

### Comment interpréter le résultat

| Diagnostic | Interprétation | Étape suivante |
|---|---|---|
| Issuer incorrect | Keycloak ne publie pas l'URL publique attendue | Corriger `KEYCLOAK_PUBLIC_URL` et la configuration hostname |
| hostname-debug montre un mauvais Frontend/Host | Le proxy ne transmet pas les en-têtes attendus ou Keycloak ne les interprète pas comme prévu | Comparer les en-têtes transmis et la valeur publique du port 8081 |
| Script public retourne HTTP 403 / Invalid origin | Le contrôle Keycloak rejette l'origine réellement envoyée au travers du tunnel | Comparer l'Origin du script et celui de la requête navigateur |
| Script retourne HTTP 400 / invalid_grant, navigateur échoue | L'origine synthétique passe, mais la requête navigateur diffère | Vérifier l'Origin réel du POST, le client, le Referer et l'éventuel appel OPTIONS |
| Script public et navigateur passent | L'échange OAuth est accepté | Rechercher l'échec après le retour de la console |

Les fichiers réseau fournis précédemment montrent que l'autorisation redirige bien vers `/admin/master/console/`, que le code est retourné au navigateur, puis qu'un appel au token endpoint est effectué. Ils ne contiennent toutefois pas le statut ni l'en-tête `Origin` du POST : ils ne permettent donc pas d'identifier à eux seuls la valeur rejetée.

## 8. CI, contrôles qualité et sécurité

Le workflow `.github/workflows/ci.yml` se déclenche sur les Pull Requests et les pushes vers `develop` et `main`. Il contrôle :
- la construction et le démarrage du Dev Container avec le lockfile figé ;
- les versions/digests des images ;
- Ruff lint et formatage ;
- les tests backend, le rapport JUnit et la couverture Cobertura ;
- le build des services, la découverte OIDC, les migrations et le catalogue ;
- le parcours réel Authorization Code + PKCE ;
- les métriques Prometheus et le tableau Grafana.

SonarQube Cloud est réservé à la branche `main` et aux Pull Requests ciblant `main`, selon le workflow actuel.

Le workflow `.github/workflows/security.yml` exécute CodeQL, Gitleaks et Trivy sur les Pull Requests et pushes vers `develop` et `main`, ainsi que lors de son exécution planifiée hebdomadaire.

Ces deux workflows réalisent la CI (construction, tests et contrôles). Le workflow `.github/workflows/release-images.yml` réalise la première étape CD : sur un tag stable `vX.Y.Z`, il vérifie les résultats CI/Security du commit sur `main`, construit les cinq images pour `amd64` et `arm64`, puis les publie dans GHCR avec SBOM et provenance attestée. Cette publication d'artefacts n'est pas un déploiement ; aucun serveur ou cluster externe n'est encore ciblé. Voir [docs/23-cicd-et-publication-ghcr.md](23-cicd-et-publication-ghcr.md).

## 9. Arrêter, redémarrer et conserver les données

```bash
# Arrêter tous les services sans supprimer les volumes
docker compose down

# Redémarrer la pile de développement
bash scripts/dev-up.sh

# Voir les services
docker compose --profile observability ps

# Arrêter uniquement la supervision
docker compose stop grafana prometheus postgres-exporter
```

**Ne pas utiliser `docker compose down -v`** sauf pour supprimer volontairement les volumes PostgreSQL, Keycloak, Grafana et Prometheus. Cette commande efface les comptes Keycloak et les données métier persistées.

## 10. Limites avant une vraie mise en production

L'environnement actuel est un prototype de développement : Keycloak est démarré en mode développement, les ports sont transférés par Codespaces, les secrets sont conservés dans un fichier local `.env`, et les services sont démarrés via Compose.

Une mise en production demanderait notamment une VM et un domaine DNS contrôlés, un reverse proxy avec TLS public géré, une image frontend statique publiée et épinglée par digest pour l'environnement hébergé (le laboratoire K3d possède déjà son image statique dédiée), un démarrage Keycloak en mode production avec PostgreSQL, une gestion centralisée des secrets, des sauvegardes/restaurations PostgreSQL et Keycloak, une politique de mise à jour des images et un déploiement Compose contrôlé avec rollback. La publication GHCR ne livre pas ces éléments. Le déploiement mono-hôte léger est suivi dans [l'issue #93](https://github.com/ramsses-tining/petite-maison-epouvante/issues/93). Le mTLS reste optionnel et son besoin sera réévalué dans [l'issue #57](https://github.com/ramsses-tining/petite-maison-epouvante/issues/57). Aucun de ces éléments ne doit être considéré comme livré par `scripts/dev-up.sh`.


## 11. Profil Kafka local et relais Outbox

### Périmètre

Kafka n'est pas démarré par le profil Compose standard. Le profil optionnel **kafka** démarre Apache Kafka 4.4.0 en mode KRaft, avec un seul nœud combiné broker/contrôleur. L'image officielle est épinglée par digest SHA-256 dans compose.yaml. Ce broker mono-nœud sert au développement et à l'intégration CI ; il n'offre ni réplication inter-nœuds ni haute disponibilité.

Le topic orders.created.v1 est créé explicitement avec trois partitions, un facteur de réplication de 1 et une rétention de sept jours. Le worker outbox-relay partage l'image API PME ; seule sa commande de démarrage diffère.

### Démarrer Kafka et le relais

~~~bash
docker compose --profile kafka up --build --detach kafka outbox-relay
docker compose ps kafka kafka-init outbox-relay
docker compose logs --tail=100 kafka kafka-init outbox-relay
~~~

Le broker est accessible depuis les autres conteneurs sur kafka:19092. Depuis l'hôte local, le port 9092 est lié uniquement à 127.0.0.1. Les interfaces Kafka ne sont donc pas exposées sur le réseau public.

Pour vérifier le topic :

~~~bash
docker compose exec -T kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:19092 --list
docker compose exec -T kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:19092 --describe --topic orders.created.v1
~~~

Pour lire les événements depuis le début :

~~~bash
docker compose exec -T kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server kafka:19092 --topic orders.created.v1 --from-beginning --property print.key=true
~~~

### Comprendre la reprise

Une commande validée écrit son événement dans outbox_events au sein de la même transaction PostgreSQL. L'API n'attend pas Kafka et ne dépend pas de sa disponibilité. Quand le profil kafka est démarré, le relais lit les événements non publiés, publie le message et n'enregistre published_at qu'après l'accusé de réception du broker.

En cas d'indisponibilité Kafka, le relais conserve l'événement en attente, incrémente attempts, renseigne une erreur courte dans last_error et réessaie avec un backoff exponentiel plafonné à 60 secondes. La livraison est au moins une fois : une panne après l'ACK Kafka mais avant le commit PostgreSQL peut produire un doublon. Le consommateur métier doit donc être idempotent grâce à event_id ; il sera ajouté dans le lot suivant.

### Arrêter Kafka

~~~bash
docker compose --profile kafka stop outbox-relay kafka-init kafka
~~~

Le volume kafka_data est conservé. Ne pas utiliser docker compose down --volumes uniquement pour arrêter Kafka : cette commande supprimerait également les volumes PostgreSQL, Keycloak, Grafana et Prometheus.

### Cible hébergée

Cette configuration locale en réplication 1 n'est pas la cible K3s. L'environnement hébergé utilisera Strimzi, plusieurs brokers, TLS, authentification et ACL, NetworkPolicies, stockage persistant et supervision de la consommation. Ce travail est suivi dans les issues #93 et #102.
