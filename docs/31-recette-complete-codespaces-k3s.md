# Recette progressive du laboratoire Codespaces et Kubernetes

Date de création : 5 décembre 2026  
Branche de référence au démarrage de cette recette : `develop` — `6aeb10f3ca3dcb0bec72aa853a46d65a16708353`  
Statut : guide de recette à dérouler avec l'utilisateur ; aucun résultat manuel n'est présumé acquis.

## 1. Objectif et méthode

Ce document organise la première recette complète du projet **La Petite Maison de l'Épouvante** dans GitHub Codespaces, depuis la synchronisation du dépôt jusqu'aux vérifications de la boutique et des services déployés dans le laboratoire Kubernetes local.

La recette doit nous permettre de répondre à des questions concrètes :

- Est-ce que le Codespace est correctement préparé et à jour ?
- Est-ce que le moteur Docker du Dev Container fonctionne ?
- Est-ce que le cluster K3d peut être créé ou redémarré sans toucher à un cluster distant ?
- Est-ce que tous les Pods, Jobs et volumes attendus sont opérationnels ?
- Est-ce que la boutique, l'API, Keycloak, PostgreSQL, Kafka, les workers, Prometheus et Grafana communiquent correctement ?
- Est-ce que les parcours client et administrateur sont utilisables dans un vrai navigateur ?
- Est-ce que les données et les stocks réagissent comme prévu après une commande et un ajustement ?
- Est-ce que les limites et les anomalies observées sont consignées avec des éléments vérifiables ?

Nous avançons **une étape à la fois**. L'utilisateur exécute uniquement les commandes demandées pour l'étape en cours, transmet la sortie et décrit ce qu'il observe dans le navigateur. Les étapes suivantes ne sont engagées qu'après analyse du résultat. Le présent document est le journal de référence : les cases, commentaires et résultats seront mis à jour à partir des observations réelles.

### Règles de conduite

1. Ne pas supposer qu'une étape a réussi parce que la commande s'est terminée ou parce qu'un workflow CI est vert.
2. Conserver les sorties utiles du terminal, les codes HTTP, les états Kubernetes et les observations du navigateur.
3. Ne jamais transmettre un mot de passe, un jeton, un cookie, un fichier de secrets ou une capture qui en contient.
4. Ne jamais rendre publics les ports Codespaces : ils doivent rester privés.
5. Ne pas supprimer les volumes, le cluster ou les ressources persistantes pour « repartir de zéro » sans décision explicite et procédure vérifiée.
6. Si une commande échoue, s'arrêter à cette étape et transmettre l'erreur complète après avoir retiré toute donnée sensible.
7. Ne pas lancer plusieurs opérations simultanément : cela rendrait le diagnostic plus difficile.

## 2. Périmètre exact de la recette

Nous testons le **laboratoire Kubernetes unique du projet**, lancé dans le Codespace par K3d et Docker-in-Docker. Il comprend trois serveurs K3s/etcd et trois agents par défaut. Tous les conteneurs nœuds partagent cependant le même hôte Codespaces : les zones sont simulées par des labels et ne représentent pas des domaines de panne physiques indépendants.

| Élément | Valeur attendue |
|---|---|
| Outil de cluster local | K3d `v5.9.0` |
| Image des nœuds Kubernetes | `rancher/k3s:v1.36.7-k3s1` |
| Client Kubernetes | `kubectl v1.36.7` |
| Nom du cluster unique | `pme-demo` |
| Contexte | `k3d-pme-demo` |
| Namespace applicatif | `pme-demo` |
| Nombre de nœuds Codespaces | 3 serveurs etcd + 3 agents (6 conteneurs nœuds) |
| Nombre d'agents en CI | 1 agent, pour respecter les ressources du runner GitHub hébergé |
| Stockage PostgreSQL | PVC local de 2 Gio |
| Stockage Kafka | PVC local de 1 Gio |
| Accès | Services ClusterIP et port-forward Codespaces |

Les composants déployés sont :

- frontend React / Vite ;
- API FastAPI ;
- PostgreSQL et migrations Alembic ;
- Keycloak et realm `pme` ;
- Kafka KRaft ;
- relais Transactional Outbox ;
- consommateur d'audit Kafka ;
- PostgreSQL Exporter ;
- Prometheus, règles d'alerte et Grafana.

### Limites à garder en tête

- Les six nœuds K3d partagent le même hôte Docker/Codespaces. L'arrêt de l'hôte interrompt donc l'ensemble du laboratoire, même si le control plane etcd conserve un quorum lors de la perte simulée d'un serveur.
- Les labels `lab-zone-1` à `lab-zone-3` reproduisent une topologie Kubernetes ; ils ne prouvent pas l'indépendance physique des zones.
- L'API, le frontend, le relais Outbox et le consommateur d'audit disposent de deux réplicas stateless répartis par hostname, avec des PodDisruptionBudgets.
- PostgreSQL, Keycloak et Kafka restent chacun en singleton dans le profil de démonstration. Leurs volumes local-path ne sont pas un stockage HA et leur perte n'est pas couverte par une bascule automatique.
- Keycloak est en mode développement et utilise son stockage H2 local dans cette configuration.
- Kafka utilise un broker unique, un facteur de réplication de 1 et un listener interne non destiné à être exposé sur Internet.
- Il n'y a pas d'Ingress, de LoadBalancer ni de domaine public géré par Kubernetes.
- Les ports Codespaces sont privés et le HTTPS du navigateur est géré par GitHub Codespaces.
- Aucune ressource cloud payante, VM, VPS ou cluster hébergé ne doit être créée pour cette recette.

Cette recette valide le démarrage d'un control plane K3s multi-serveurs avec etcd et l'orchestration de plusieurs workloads stateless. Elle ne prouve **ni l'indépendance physique des hôtes, ni la HA des données PostgreSQL/Kafka, ni une reprise après sinistre, ni une mise en production**. Les stockages CSI, CNPG/Strimzi répliqués, sauvegardes hors cluster et bascules sur infrastructure indépendante restent suivis par les issues #102 et #93.

## 3. Résultats déjà confirmés avant la recette manuelle

Ces points proviennent des contrôles automatisés déjà exécutés ; ils ne remplacent pas les vérifications dans le Codespace.

| Contrôle | Résultat initial |
|---|---|
| CI post-fusion de la PR #121 | Réussi |
| Security post-fusion de la PR #121 | Réussi |
| Déploiement K3d dans le runner GitHub Actions | Réussi |
| Publication CD des images de développement | Réussie |
| Six scénarios Playwright en CI | Réussis sur le run documenté dans l'issue #89 |
| Démarrage réel dans le Codespace de l'utilisateur | À effectuer |
| Vérification visuelle réelle des pages et de la scène 3D | À effectuer |
| Recette manuelle des comptes de démonstration | À effectuer |
| Vérification manuelle de Kafka et de la supervision | À effectuer |

Références des validations post-fusion de la PR #121 :

- [CI](https://github.com/ramsses-tining/petite-maison-epouvante/actions/runs/47481385641)
- [Security](https://github.com/ramsses-tining/petite-maison-epouvante/actions/runs/47481385568)
- [K3d runtime](https://github.com/ramsses-tining/petite-maison-epouvante/actions/runs/47481385574)
- [CD](https://github.com/ramsses-tining/petite-maison-epouvante/actions/runs/47481385599)

## 4. Précautions avant toute commande

### Ne pas exécuter ces commandes pendant la recette

Les commandes suivantes sont destructrices ou sortent du périmètre et ne doivent pas être utilisées pour résoudre un problème sans analyse préalable :

- `k3d cluster delete` ;
- `kubectl delete pvc` ou suppression du namespace `pme-demo` ;
- `docker compose down -v` ;
- suppression manuelle de `.local/k8s-demo` ou de `.local/k8s-demo-secrets.env` ;
- suppression des Pods PostgreSQL ou Kafka pour tenter de réparer les données ;
- modification des permissions des ports Codespaces en Public.

La commande d'arrêt prévue pour cette démonstration est :

~~~bash
bash scripts/k8s-demo.sh stop
~~~

Elle arrête les port-forward et met le cluster K3d en pause. Elle ne supprime pas le cluster ni ses données persistées.

### Protection des identifiants

Les mots de passe générés par l'orchestrateur sont stockés localement dans :

~~~text
.local/k8s-demo-secrets.env
~~~

Le fichier doit rester ignoré par Git et protégé en mode Unix `0600`. Pour retrouver localement les mots de passe métier, le terminal peut afficher :

~~~bash
grep -E '^(PME_CUSTOMER_PASSWORD|PME_ADMIN_PASSWORD)=' .local/k8s-demo-secrets.env
~~~

Pour les comptes techniques Keycloak et Grafana :

~~~bash
grep -E '^(KEYCLOAK_ADMIN_PASSWORD|GRAFANA_ADMIN_PASSWORD)=' .local/k8s-demo-secrets.env
~~~

Ces commandes doivent être exécutées uniquement dans le Codespace. **Ne pas copier leur résultat dans cette conversation, une issue, une PR ou une capture d'écran.** Transmettre uniquement le nom du compte utilisé et le résultat de la connexion.

## 5. Déroulement détaillé

### Étape 0 — Ouvrir et synchroniser le Codespace

**Objectif :** travailler sur le dernier état de `develop` sans écraser un changement local.

Dans le Codespace, ouvrir un terminal et exécuter :

~~~bash
cd /workspaces/petite-maison-epouvante
git status --short --branch
~~~

**Ce qu'il faut vérifier :**

- le terminal se trouve bien dans le dépôt ;
- le nom de branche est visible ;
- il n'y a pas de modification locale non enregistrée ni de fichier non suivi important.

Si Git affiche des lignes de fichiers modifiés ou non suivis, **ne pas faire de pull, de reset, de stash ou de checkout forcé**. Transmettre d'abord la sortie pour décider comment préserver le travail.

Si le répertoire est propre, exécuter :

~~~bash
git fetch origin
git switch develop
git pull --ff-only origin develop
git rev-parse --short HEAD
~~~

Résultat attendu : la branche locale `develop` est à jour et le pull est effectué en fast-forward. Conserver le SHA affiché pour le journal de recette.

Si `git switch develop` ou le pull échoue, ne pas improviser une commande de correction : transmettre le message exact.

**À consigner :**

- branche et SHA ;
- résultat de `git status --short --branch` ;
- éventuelle erreur de synchronisation.

### Étape 1 — Vérifier l'environnement du Dev Container

**Objectif :** confirmer que le Codespace est un environnement Linux avec les outils nécessaires.

Exécuter :

~~~bash
uname -s
python3 --version
curl --version | head -n 1
sha256sum --version | head -n 1
docker --version
docker compose version
docker info --format 'Docker engine: {{.ServerVersion}}'
~~~

Puis vérifier l'aide de l'orchestrateur, sans démarrer le cluster :

~~~bash
bash scripts/k8s-demo.sh help
~~~

**Résultat attendu :**

- système Linux ;
- Python 3, curl et sha256sum disponibles ;
- Docker Engine accessible depuis le terminal ;
- Docker Compose v2 disponible ;
- l'aide décrit les commandes `up`, `status`, `stop` et `help`.

Le script télécharge si nécessaire K3d et kubectl dans `.local/bin`, vérifie leurs sommes SHA-256 officielles, puis utilise des versions fixes. Il ne doit pas nécessiter une installation manuelle avec `sudo`.

**À consigner :** versions exactes affichées et résultat de `docker info`. Ne pas envoyer de configuration Docker contenant des identifiants.

### Étape 2 — Vérifier les conteneurs et les ports avant le déploiement

**Objectif :** éviter un conflit entre les ports de Docker Compose et les port-forward Kubernetes.

Exécuter :

~~~bash
docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'
docker compose --profile observability ps
~~~

Contrôler ensuite les ports utilisés par l'orchestrateur :

~~~bash
python3 - <<'PY'
import socket

for port in (5173, 8081, 8000, 3000, 9090):
    with socket.socket() as sock:
        sock.settimeout(0.5)
        busy = sock.connect_ex(("127.0.0.1", port)) == 0
    print(f"{port}: {'OCCUPE' if busy else 'libre'}")
PY
~~~

Les ports sont affectés ainsi :

| Port | Service |
|---:|---|
| 5173 | Boutique React |
| 8081 | Keycloak |
| 8000 | API FastAPI |
| 3000 | Grafana |
| 9090 | Prometheus |

**Résultat attendu :** les cinq ports sont libres avant le lancement des port-forward.

Si un port est occupé, ne pas tuer le processus au hasard. Transmettre la sortie de `docker ps`, de `docker compose ps` et du contrôle des ports. Nous identifierons d'abord le service qui l'utilise. Si c'est l'ancienne pile Compose du projet, nous déciderons ensemble de l'arrêter proprement sans supprimer ses volumes.

### Étape 3 — Démarrer le laboratoire Kubernetes

**Objectif :** créer ou réutiliser le cluster local et déployer tous les composants.

Depuis la racine du dépôt, après validation des étapes 0 à 2 :

~~~bash
bash scripts/k8s-demo.sh
~~~

Le script réalise automatiquement les opérations suivantes :

1. vérifie Linux, Docker, les outils et le moteur Docker ;
2. télécharge ou réutilise K3d et kubectl dans `.local/bin` ;
3. crée ou redémarre le cluster unique `pme-demo` avec trois serveurs etcd et trois agents par défaut (la CI peut réduire le pool d'agents) ;
4. vérifie les six nœuds attendus, applique les labels de rôles et les trois zones de laboratoire, puis valide l'état Ready et le contrôle etcd ;
5. utilise le contexte `k3d-pme-demo` sans sélectionner un cluster distant ;
6. prépare les Secrets et ConfigMaps locaux nécessaires ;
7. applique les manifests Kustomize dans le namespace `pme-demo` ;
8. attend PostgreSQL, Keycloak et Kafka ;
9. attend les Jobs de migration, de configuration OIDC, de création des comptes, d'initialisation Kafka et du compte exporter ;
10. attend les Deployments API, frontend, relais Outbox, consommateur d'audit, exporter PostgreSQL, Prometheus et Grafana ;
11. charge les données de démonstration de façon idempotente ;
12. ouvre les port-forward Codespaces ;
13. vérifie les endpoints HTTP, l'issuer OIDC, le catalogue, les magasins et le stock initial ;
14. vérifie les quatre cibles Prometheus, `pg_up=1` et les règles d'alerte ;
15. affiche les URLs et les commandes locales permettant de retrouver les mots de passe.

**Pendant cette étape :**

- laisser le terminal ouvert ;
- ne pas interrompre le script pendant les téléchargements, déploiements ou migrations ;
- ne pas lancer une deuxième fois le script dans un autre terminal ;
- ne pas copier les mots de passe affichés par les commandes de récupération ;
- si le script échoue, conserver le message d'erreur et le diagnostic Kubernetes imprimé à la fin.

**Résultat attendu :** la commande se termine avec succès et affiche les cinq accès (boutique, Keycloak, API, Grafana et Prometheus).

Si le déploiement échoue, ne pas lancer `stop`, supprimer un Pod ou recommencer immédiatement. Envoyer la sortie à partir de la première erreur jusqu'au diagnostic final ; nous examinerons les Pods, Jobs et événements concernés.

### Étape 4 — Vérifier l'état Kubernetes après le démarrage

**Objectif :** contrôler ce que Kubernetes a réellement démarré, indépendamment du message final du script.

Exécuter :

~~~bash
bash scripts/k8s-demo.sh status
~~~

Puis :

~~~bash
.local/bin/kubectl --context k3d-pme-demo get nodes -o wide -L pme.io/role -L topology.kubernetes.io/zone
.local/bin/kubectl --context k3d-pme-demo -n pme-demo get pods -o wide
.local/bin/kubectl --context k3d-pme-demo -n pme-demo get jobs
.local/bin/kubectl --context k3d-pme-demo -n pme-demo get deployments,statefulsets,services,pvc
~~~

**Ce qu'il faut vérifier :**

- les trois serveurs K3s et les trois agents sont `Ready` (en CI, un seul agent est utilisé) ;
- les Pods attendus sont `Running` et leurs conteneurs sont prêts ;
- les Deployments `api`, `frontend`, `outbox-relay` et `order-audit-consumer` ont deux réplicas prêts ;
- les StatefulSets `postgres`, `keycloak` et `kafka` restent à un replica dans ce profil de démonstration ;
- les Jobs ponctuels sont terminés avec succès ;
- les PVC PostgreSQL et Kafka sont `Bound` ;
- aucun Pod n'est durablement en `CrashLoopBackOff`, `ImagePullBackOff`, `Pending` ou en redémarrage répété.

Ne pas présenter ce résultat comme une HA de production : le quorum etcd est multi-serveurs et les workloads stateless sont répliqués, mais les six nœuds restent sur un seul hôte et les StatefulSets de données restent en singleton.

Si un objet ne correspond pas à ces états, transmettre les sorties avant de continuer. En cas de diagnostic complémentaire, nous pourrons récupérer les événements et les logs ciblés sans toucher aux volumes.

### Étape 5 — Vérifier les endpoints des services

**Objectif :** confirmer que les interfaces répondent bien sur les ports transférés.

Exécuter dans le terminal :

~~~bash
curl -fsS http://127.0.0.1:8000/health
curl -fsS http://127.0.0.1:8000/ready
curl -fsS http://127.0.0.1:8081/realms/pme/.well-known/openid-configuration \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["issuer"])'
curl -fsS http://127.0.0.1:3000/api/health
curl -fsS http://127.0.0.1:9090/-/ready
curl -sS -o /dev/null -w 'Frontend HTTP %{http_code}\n' http://127.0.0.1:5173/
~~~

**Résultat attendu :**

- l'API renvoie une réponse de santé et de disponibilité ;
- la découverte OIDC renvoie un issuer se terminant par `/realms/pme` et correspondant au domaine public Codespaces de Keycloak ;
- Grafana répond à son endpoint de santé ;
- Prometheus répond à `/-/ready` ;
- le frontend renvoie un code HTTP réussi.

Si une réponse n'est pas conforme, ne pas modifier manuellement les URLs OIDC ou les Web Origins. Nous examinerons le résultat et les logs avant de modifier la configuration.

### Étape 6 — Vérifier les ports et les interfaces dans Codespaces

**Objectif :** ouvrir les interfaces à partir du navigateur.

Dans l'onglet **Ports** de VS Code / Codespaces, retrouver :

| Port | Page à ouvrir | Vérification |
|---:|---|---|
| 5173 | Boutique | Accueil et catalogue |
| 8081 | Keycloak | Page Keycloak et realm `pme` |
| 8000 | API | `/health` et `/docs` |
| 3000 | Grafana | Connexion et tableau de bord |
| 9090 | Prometheus | `/targets` et `/alerts` |

Vérifier que les ports sont en visibilité **Private**. Ne pas choisir **Public**.

Les URL exactes sont celles imprimées par `bash scripts/k8s-demo.sh`. Dans Codespaces, elles utilisent le domaine de transfert HTTPS de GitHub ; ne pas construire soi-même une URL à partir d'un ancien Codespace.

**À consigner :** pour chaque port, indiquer si la page s'ouvre, le code ou le message d'erreur observé et, si nécessaire, joindre une capture sans donnée sensible.

### Étape 7 — Recette du parcours client

**Objectif :** vérifier un vrai parcours navigateur avec le compte de démonstration client.

Le compte à utiliser est :

- identifiant : `client-demo` ;
- realm : `pme` ;
- rôle attendu : `customer`.

Retrouver son mot de passe localement avec la commande de la section 4. Ne jamais le transmettre.

Dans le navigateur :

1. ouvrir la boutique ;
2. vérifier que la page d'accueil est complète et que le catalogue est accessible ;
3. ouvrir une fiche produit ;
4. choisir un magasin et vérifier les informations de disponibilité ;
5. ajouter un produit au panier ;
6. modifier sa quantité ;
7. retirer l'article et vérifier le panier vide ;
8. se connecter avec `client-demo` ;
9. vérifier que le profil ou l'espace client est accessible ;
10. ajouter un produit au panier ;
11. valider une commande de démonstration ;
12. vérifier le message de confirmation et l'apparition de la commande dans l'historique ;
13. se déconnecter.

**Ce qu'il faut vérifier :**

- la redirection vers Keycloak est correcte ;
- la connexion revient à la boutique sans erreur OIDC ;
- le catalogue, les prix et les magasins s'affichent ;
- le panier réagit correctement ;
- la commande est persistée et visible dans l'historique du compte connecté ;
- aucune page ou action d'administration n'est proposée au compte client.

Le paiement est simulé : aucune carte bancaire ne doit être saisie et aucun paiement réel n'est déclenché.

**Important pour les données :** la création d'une commande réserve ou décrémente le stock selon les règles métier. Noter le produit, le magasin et la quantité affichée avant et après la commande. Ne pas tenter de remettre le stock à sa valeur initiale manuellement.

### Étape 8 — Recette de l'administration

**Objectif :** contrôler les droits du compte administrateur métier et les opérations catalogue/stock.

Le compte à utiliser est :

- identifiant : `admin-demo` ;
- realm : `pme` ;
- rôles attendus : `customer` et `admin`.

Il est différent du compte technique `admin` du realm `master`, qui administre le serveur Keycloak.

Dans le navigateur :

1. terminer la session client ;
2. se connecter avec `admin-demo` ;
3. vérifier que le lien ou panneau **Administration** apparaît ;
4. créer un produit de recette avec un SKU unique, par exemple `RECETTE-20261205-01` (vérifier qu'il n'existe pas déjà) ;
5. vérifier que le produit est créé sans erreur ;
6. sélectionner un magasin ;
7. ajouter quelques unités au stock avec un motif explicite, par exemple « Test de recette Codespaces » ;
8. vérifier la nouvelle quantité ;
9. consulter le journal des mouvements et vérifier l'acteur, le motif, la variation et les quantités avant/après ;
10. modifier le nom ou le prix du produit ;
11. désactiver le produit ;
12. vérifier qu'il n'apparaît plus dans le catalogue public et qu'il n'est plus commandable ;
13. terminer la session administrateur.

**Ce qu'il faut vérifier :**

- un compte ayant le rôle `admin` peut effectuer ces opérations ;
- les erreurs de validation sont visibles ;
- le stock ne devient jamais négatif ;
- le mouvement est enregistré avec son motif ;
- la désactivation ne supprime pas l'historique ;
- un client sans rôle `admin` ne voit pas le panneau d'administration.

Le test automatisé Playwright couvre déjà les principaux scénarios de création, ajustement, modification et désactivation. Cette étape vérifie leur fonctionnement visuel dans le Codespace de l'utilisateur.

Les produits créés pendant la recette ne sont pas supprimés physiquement. Le produit de test doit être désactivé à la fin.

### Étape 9 — Vérifier Kafka et le flux Outbox

**Objectif :** vérifier que le broker et les deux workers sont opérationnels, puis observer le traitement d'un événement de commande.

Dans le terminal, exécuter :

~~~bash
.local/bin/kubectl --context k3d-pme-demo -n pme-demo get statefulset kafka
.local/bin/kubectl --context k3d-pme-demo -n pme-demo get deployment outbox-relay order-audit-consumer
.local/bin/kubectl --context k3d-pme-demo -n pme-demo logs deployment/outbox-relay --tail=80
.local/bin/kubectl --context k3d-pme-demo -n pme-demo logs deployment/order-audit-consumer --tail=80
~~~

**Ce qu'il faut vérifier :**

- le StatefulSet Kafka est prêt ;
- les Deployments `outbox-relay` et `order-audit-consumer` sont prêts ;
- les logs ne montrent pas d'erreur de connexion Kafka répétée ou de boucle de redémarrage ;
- après la commande client de l'étape 7, le relais traite l'événement et le consommateur peut le traiter.

Le flux attendu est le suivant :

1. FastAPI écrit la commande et l'événement `order.created` dans la même transaction PostgreSQL ;
2. le relais lit l'événement Outbox et le publie dans le topic `orders.created.v1` ;
3. le relais ne marque l'événement publié qu'après l'accusé du broker ;
4. le consommateur d'audit écrit l'événement de façon idempotente ;
5. les erreurs transitoires peuvent être réessayées et les erreurs durables dirigées vers la DLQ.

La garantie prévue est une livraison **au moins une fois**, avec consommateur idempotent. Il ne faut pas présenter ce flux comme un exactly-once global entre PostgreSQL et Kafka.

Si les logs ne sont pas explicites, ne pas supposer que le flux est en échec ou en réussite. Transmettre les extraits utiles : nous choisirons ensuite un contrôle ciblé en base, métriques ou logs.

### Étape 10 — Vérifier Prometheus et les alertes

**Objectif :** confirmer que les quatre cibles métier sont bien collectées et que les règles sont chargées.

Dans Prometheus, ouvrir :

- `/targets` ;
- `/alerts`.

Les quatre jobs attendus dans le script sont :

| Job Prometheus | Composant |
|---|---|
| `fastapi` | API FastAPI |
| `postgres` | PostgreSQL via postgres_exporter |
| `keycloak` | Métriques Keycloak |
| `kafka-order-audit-consumer` | Consommateur d'audit Kafka |

Les quatre cibles doivent être `UP`. La métrique `pg_up` doit valoir `1`.

Les règles suivantes doivent être présentes :

- `PmeScrapeTargetDown` ;
- `PmePostgresUnavailable` ;
- `PmeKafkaOrderConsumerDeadLettered`.

Ne pas provoquer artificiellement une panne pendant cette première vérification. Nous ferons les éventuels tests de déclenchement dans une étape distincte, après avoir validé le fonctionnement normal.

### Étape 11 — Vérifier Grafana

**Objectif :** confirmer que le tableau de bord PME est accessible et reçoit des données.

Ouvrir Grafana sur le port 3000 et utiliser le compte technique `admin`. Récupérer le mot de passe localement, sans le transmettre.

Vérifier :

1. la connexion à Grafana ;
2. la présence du tableau de bord PME provisionné ;
3. la disponibilité de la source Prometheus ;
4. les panneaux de santé des services ;
5. les métriques PostgreSQL ;
6. les métriques HTTP FastAPI ;
7. les métriques Kafka du consommateur et les panneaux liés aux retries/DLQ lorsqu'ils ont des données.

Un panneau vide n'est pas nécessairement une panne : certaines métriques n'apparaissent qu'après un événement ou une requête. Noter le nom du panneau, son état et la période sélectionnée avant de conclure.

Aucun canal de notification externe Alertmanager n'est configuré dans ce laboratoire. Les alertes sont consultables dans Prometheus et les panneaux Grafana ; aucune notification e-mail ou Slack n'est attendue.

### Étape 12 — Vérifier l'expérience 3D et l'affichage mobile

**Objectif :** réaliser une vérification visuelle que les tests automatisés ne peuvent pas remplacer.

Sur un navigateur desktop compatible :

1. ouvrir la page d'accueil ;
2. vérifier que la scène du cabinet de curiosités se charge ;
3. vérifier que le texte et le bouton d'accès au catalogue restent lisibles ;
4. ouvrir une fiche produit et observer le livre 3D ;
5. vérifier que le catalogue et les actions restent utilisables au clavier.

Sur un navigateur mobile réel ou en émulation :

1. ouvrir la boutique à une largeur proche de 390 pixels ;
2. vérifier que le menu, les cartes, le panier et les boutons restent utilisables ;
3. vérifier que le décor ne masque pas le contenu ;
4. vérifier que l'expérience reste compréhensible lorsque les animations sont réduites.

Le fallback prévu est l'illustration locale lorsque WebGL 2 n'est pas disponible. La scène doit également respecter `prefers-reduced-motion`. Ne pas désactiver globalement WebGL dans le navigateur sans consigne : le test automatisé CI couvre déjà le blocage WebGL et le mode de mouvement réduit.

### Étape 13 — Bilan, arrêt et conservation des preuves

Lorsque les vérifications souhaitées sont terminées, exécuter :

~~~bash
bash scripts/k8s-demo.sh status
bash scripts/k8s-demo.sh stop
~~~

La commande `stop` arrête les port-forward et met l'unique cluster K3d en pause ; elle ne supprime pas les PVC ni les données. Le cluster mono-serveur créé par l'ancienne version du script ne peut pas être converti en etcd HA : après avoir sauvegardé ce qui doit l'être, sa recréation demande une suppression explicite de `pme-demo`, puis un nouveau `bash scripts/k8s-demo.sh`. Le script ne supprime jamais l'ancien cluster automatiquement. Ne pas supprimer les volumes pour résoudre un incident sans diagnostic.

Conserver :

- SHA de la branche testée ;
- sortie de démarrage (sans secret) ;
- états Pods, Jobs, Deployments, StatefulSets et PVC ;
- résultats HTTP ;
- ports accessibles ou non ;
- résultats de connexion client/admin ;
- résultat du panier et de la commande ;
- vérifications d'administration et du journal de stock ;
- état Kafka et extraits de logs ;
- cibles Prometheus, règles et observation Grafana ;
- résultat de la recette 3D/mobile ;
- anomalies rencontrées et actions correctives.

## 6. Point de vigilance sur les redémarrages et les données de démonstration

Le script d'orchestration attend six produits et deux magasins. Pour le stock, il vérifie la cohérence entre la quantité réellement enregistrée et le booléen de disponibilité, sans imposer une quantité initiale figée.

En parallèle, le seed de démonstration est conçu pour ne pas remettre à zéro les stocks déjà modifiés. Une commande client ou un ajustement administrateur peut donc modifier durablement les quantités dans le PVC PostgreSQL. La recette vérifie désormais l'invariant de disponibilité sans réinitialiser ni figer les stocks modifiés.

**Consigne pour cette première recette :** après la commande de démonstration ou les ajustements de stock, ne pas relancer `bash scripts/k8s-demo.sh` sans avoir partagé le résultat avec l'équipe de suivi. Utiliser `bash scripts/k8s-demo.sh status` pour observer le cluster. Nous déciderons ensuite s'il faut corriger la vérification de démarrage afin qu'elle contrôle un invariant durable plutôt qu'une quantité initiale figée, sans réinitialiser les données utilisateur.

Cette limitation est un point à confirmer pendant la recette ; elle ne doit pas être masquée par une suppression du PVC ou une remise à zéro manuelle.

## 7. Procédure de transmission des résultats

À la fin de chaque étape, transmettre les informations sous cette forme :

~~~text
Étape :
Commande exécutée :
Résultat terminal :
Ce que j'observe dans le navigateur :
Code HTTP / état Kubernetes si disponible :
Erreur éventuelle :
Capture jointe : oui/non (sans secret)
~~~

Pour les commandes multi-lignes, transmettre la sortie complète à partir de la commande lancée jusqu'au retour du prompt. Pour les erreurs, conserver le premier message d'échec et le diagnostic qui suit.

Ne jamais transmettre :

- le contenu de `.local/k8s-demo-secrets.env` ;
- les valeurs de mot de passe ;
- un access token, refresh token, cookie ou code OAuth ;
- un export de stockage navigateur ;
- un fichier `.env` ou un Secret Kubernetes.

## 8. Journal de recette — à mettre à jour au fil des séances

| Étape | Contrôle | État | Date / preuve / commentaire |
|---|---|---|---|
| 0 | Synchronisation de `develop` dans Codespaces | À faire | |
| 1 | Environnement Linux, Docker et outils | À faire | |
| 2 | Conteneurs Compose et ports disponibles | À faire | |
| 3 | Lancement de `bash scripts/k8s-demo.sh` | À faire | |
| 4 | Nœud, Pods, Jobs, Deployments, StatefulSets et PVC | À faire | |
| 5 | Santé HTTP et découverte OIDC | À faire | |
| 6 | Ports Codespaces privés et interfaces accessibles | À faire | |
| 7 | Parcours client, panier, commande et historique | À faire | |
| 8 | Parcours administrateur, catalogue et journal de stock | À faire | |
| 9 | Kafka, relais Outbox et consommateur | À faire | |
| 10 | Cibles Prometheus et règles d'alerte | À faire | |
| 11 | Connexion Grafana et tableaux de bord | À faire | |
| 12 | Scène 3D, fiche produit, mobile et accessibilité | À faire | |
| 13 | Bilan et arrêt sans suppression des données | À faire | |

États autorisés : **À faire**, **En cours**, **Réussi**, **Échec**, **Bloqué**, **À reprendre**.

Une étape ne passe à **Réussi** qu'après réception et examen de sa preuve. En cas d'échec, noter l'erreur, créer ou mettre à jour le ticket concerné, corriger via une branche et une PR, puis rejouer les contrôles affectés.

## 9. Suivi des issues liées à la recette

- [#78 — Administration du catalogue et des stocks](https://github.com/ramsses-tining/petite-maison-epouvante/issues/78) : à clôturer seulement après la recette manuelle réelle du compte `admin-demo`.
- [#80 — Refonte immersive 3D](https://github.com/ramsses-tining/petite-maison-epouvante/issues/80) : à clôturer seulement après les vérifications visuelles desktop/mobile et fallback.
- [#89 — Tests E2E Playwright](https://github.com/ramsses-tining/petite-maison-epouvante/issues/89) : les six scénarios automatisés sont déjà intégrés et passés en CI ; vérifier la cohérence de l'état GitHub après la fusion de la PR #101.
- [#104 — Flux métier Kafka](https://github.com/ramsses-tining/petite-maison-epouvante/issues/104) : mettre à jour les cases livrées et conserver les tests de résilience, duplication et DLQ encore à valider.
- [#57 — Transport sécurisé et observabilité](https://github.com/ramsses-tining/petite-maison-epouvante/issues/57) : compléter selon le résultat de la recette et la cible d'hébergement.
- [#91 — Protection des branches et tags](https://github.com/ramsses-tining/petite-maison-epouvante/issues/91) : chantier de gouvernance GitHub indépendant des tests applicatifs.
- [#102 — Architecture K3s HA](https://github.com/ramsses-tining/petite-maison-epouvante/issues/102) et [#93 — Déploiement K3s HA](https://github.com/ramsses-tining/petite-maison-epouvante/issues/93) : travaux futurs, sans provisionnement d'infrastructure payante pendant la présente recette.


## Démarrage lent et indisponibilité transitoire de l'API Kubernetes

Sur un Codespace chargé, PostgreSQL, Grafana, Prometheus et postgres-exporter peuvent mettre plus de temps à ouvrir leur endpoint de santé lors d'un démarrage à froid. Les manifests donnent maintenant jusqu'à cinq minutes à ces composants avec une `startupProbe` avant d'activer leurs sondes de vie et de disponibilité. Keycloak, Kafka, l'API et le frontend possèdent déjà leur propre fenêtre de démarrage.

L'orchestrateur relance également les commandes d'attente de rollout et de fin de Jobs uniquement lorsqu'elles échouent explicitement avec `ServiceUnavailable` ou `apiserver not ready`. Il vérifie d'abord le endpoint Kubernetes `/readyz`, puis retente la même attente. Une vraie erreur de Pod, un délai de rollout dépassé ou un Job en échec reste bloquant : ces résultats ne sont pas masqués.

Si un démarrage s'interrompt encore, **ne pas supprimer le cluster, les PVC, le namespace ou les Secrets** et ne pas relancer immédiatement l'orchestrateur. Conserver le cluster en place, puis relever ces diagnostics sans mutation :

~~~bash
cd /workspaces/petite-maison-epouvante
echo "=== Ressources du Codespace ==="
free -h
nproc
docker stats --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.MemPerc}}'

echo "=== Santé du control-plane ==="
.local/bin/kubectl --context k3d-pme-demo get --raw='/readyz?verbose' || true
.local/bin/kubectl --context k3d-pme-demo get nodes -o wide

echo "=== Pods, redémarrages et événements ==="
.local/bin/kubectl --context k3d-pme-demo -n pme-demo get pods -o wide
.local/bin/kubectl --context k3d-pme-demo -n pme-demo get events --sort-by=.lastTimestamp | tail -n 40

echo "=== Mémoire et état des nœuds K3d ==="
docker inspect --format '{{.Name}} OOM={{.State.OOMKilled}} Exit={{.State.ExitCode}}' \\
  k3d-pme-demo-server-0 k3d-pme-demo-server-1 k3d-pme-demo-server-2 \\
  k3d-pme-demo-agent-0 k3d-pme-demo-agent-1 k3d-pme-demo-agent-2
~~~

Ces sorties permettent de distinguer une surcharge mémoire/CPU du Codespace, un redémarrage de containerd ou une indisponibilité temporaire de l'API Kubernetes. Elles ne contiennent pas les mots de passe du fichier `.local/k8s-demo-secrets.env` ; ne pas ajouter le contenu de ce fichier aux diagnostics.

Le nombre d'agents est configurable avec `PME_K3D_AGENTS` lors de la création d'un nouveau cluster. La CI utilise un seul agent pour limiter les ressources du runner GitHub. Ne pas modifier ce nombre sur un cluster existant sans vérifier sa topologie : le script attend une correspondance exacte entre les nœuds K3d et le nombre d'agents configuré.
