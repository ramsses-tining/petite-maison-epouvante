# Laboratoire K3d multi-nœuds — cluster unique du projet

Date : 5 décembre 2026  
Cluster : `pme-demo`  
Contexte Kubernetes : `k3d-pme-demo`  
Script de référence : `scripts/k8s-demo.sh`

## Objectif

Le projet utilise un seul cluster Kubernetes local dans le Codespace. Le laboratoire K3d n'est pas un deuxième environnement applicatif : il remplace l'ancien cluster mono-serveur et déploie dans le même contexte la boutique, l'API, PostgreSQL, Keycloak, Kafka, les workers, Prometheus et Grafana.

La topologie par défaut est :

- trois serveurs K3s avec etcd embarqué ;
- trois agents K3s pour les workloads ;
- un load balancer K3d pour l'accès à l'API Kubernetes ;
- un namespace applicatif `pme-demo` ;
- un seul contexte `k3d-pme-demo`.

K3d initialise le premier serveur avec `--cluster-init`, puis fait rejoindre les deux autres membres au datastore etcd. Le nombre impair de serveurs permet de conserver un quorum après la perte d'un membre, tant que deux serveurs restent opérationnels.

## Rôles et domaines de topologie

Le script applique les labels suivants :

| Nœud | Label `pme.io/role` | Zone de laboratoire |
|---|---|---|
| `k3d-pme-demo-server-0` | `control-plane` | `lab-zone-1` |
| `k3d-pme-demo-server-1` | `control-plane` | `lab-zone-2` |
| `k3d-pme-demo-server-2` | `control-plane` | `lab-zone-3` |
| `k3d-pme-demo-agent-0` | `worker` | `lab-zone-1` |
| `k3d-pme-demo-agent-1` | `worker` | `lab-zone-2` |
| `k3d-pme-demo-agent-2` | `worker` | `lab-zone-3` |

Les noms de conteneurs K3d sont préfixés par `k3d-`. Les zones sont des labels Kubernetes de laboratoire ; elles ne sont pas la preuve de trois zones physiques ou de trois machines indépendantes.

Les workloads de démonstration sont dirigés vers les agents avec `nodeSelector: pme.io/role=worker`. L'API, le frontend, le relais Outbox et le consommateur d'audit ont deux réplicas et une contrainte de répartition par hostname. Leurs PodDisruptionBudgets conservent au moins un Pod disponible lors d'une opération d'éviction volontaire. Les services stateful de démonstration restent à un replica.

## Limites explicitement assumées

Ce laboratoire permet de démontrer et de tester :

- un control plane K3s multi-serveurs avec etcd ;
- le quorum API après arrêt d'un serveur, tant que deux serveurs restent disponibles ;
- la planification sur plusieurs agents ;
- la répartition des réplicas stateless ;
- les probes, les Services Kubernetes et les PodDisruptionBudgets ;
- les pipelines et les vérifications de déploiement de la même application.

Il ne prouve pas :

- la tolérance à la perte de l'hôte Codespaces/Docker, qui héberge les six conteneurs ;
- l'indépendance physique des zones simulées ;
- la réplication ou le failover de PostgreSQL, Keycloak ou Kafka dans le profil de démonstration ;
- la haute disponibilité du stockage local-path ;
- une sauvegarde externe ou une restauration PRA.

PostgreSQL, Keycloak et Kafka restent volontairement des StatefulSets mono-réplique dans le profil `pme-demo`. Les manifests CloudNativePG et Strimzi des dossiers `deploy/k3s/postgres-ha` et `deploy/k3s/kafka-ha` décrivent les composants de données de la cible HA ; ils ne sont pas activés par le simple démarrage du laboratoire. Leur déploiement dans ce même cluster demandera le stockage approprié et une recette distincte, sans créer un autre cluster.

## Démarrage et vérification

Depuis la racine du dépôt dans le Codespace :

```bash
bash scripts/k8s-demo.sh
```

Le script :
 
1. télécharge K3d et kubectl dans `.local/bin` et vérifie leurs empreintes SHA-256 ;
2. crée ou redémarre le cluster unique `pme-demo` ;
3. attend l'enregistrement des objets Node correspondant exactement aux trois serveurs et aux agents attendus : la vérification est réessayée pendant une fenêtre bornée pour absorber le délai de propagation de l'API Kubernetes après la création ; si la topologie reste incorrecte, le script échoue sans supprimer le cluster ni ses volumes ;
4. attend que l'add-on Traefik fourni par K3s et ses CRD soient effectivement prêts (jusqu'à cinq minutes, car l'installation de l'add-on est asynchrone) ;
5. applique les labels de rôles et les trois zones de laboratoire ;
6. vérifie la version Kubernetes 1.36.x, le contrôle etcd `/readyz` et les CRD Traefik ;
7. déploie les composants applicatifs, les Ingress et les middlewares du point d'entrée ; après l'application, attend le retour du contrôle `/readyz` de l'API Kubernetes avant de poursuivre ; 
8. attend PostgreSQL, Keycloak et Kafka, puis les Jobs de migration et de provisionnement ; lors d'une première installation, ne redémarre pas les Pods qui viennent d'être créés ; lors d'une reprise, redémarre uniquement les workloads déjà présents, un par un, en attendant chaque rollout avant le suivant ;
9. contrôle l'issuer OIDC, les en-têtes HTTP, les refus d'accès anonymes, les bundles JavaScript/CSS issus de `dist/`, `/runtime-config.js`, les métriques, le catalogue et le placement des Pods ;
10. ouvre le point d'entrée Traefik sur le port privé 18765 (configurable avec `PME_EDGE_PORT`) ainsi que les ports de diagnostic Codespaces en visibilité privée.


Le redémarrage des workloads est volontairement séquentiel. Le script ne lance pas un `rollout restart` en bloc immédiatement après le premier `kubectl apply` : les nouveaux Pods sont déjà en cours de création et une seconde vague simultanée augmenterait inutilement la charge du control plane. Sur un cluster existant, les workloads sont redémarrés uniquement après la disponibilité des StatefulSets et des Jobs d'initialisation. Si l'API répond temporairement `ServiceUnavailable` ou `apiserver not ready`, le script vérifie `/readyz` pendant une fenêtre bornée ; à défaut de retour à Ready, il arrête le déploiement sans supprimer le cluster ni ses volumes.

Vérifier la topologie :

```bash
.local/bin/kubectl --context k3d-pme-demo get nodes -o wide \
  -L pme.io/role -L topology.kubernetes.io/zone
```

Vérifier le placement des Pods :

```bash
.local/bin/kubectl --context k3d-pme-demo -n pme-demo get pods -o wide
```

Vérifier le quorum de l'API :

```bash
.local/bin/kubectl --context k3d-pme-demo get --raw='/readyz?verbose' | grep -i etcd
```

Le contrôle automatisé correspondant est :

```bash
python3 scripts/check_k3d_lab_topology.py \
  --context k3d-pme-demo \
  --expected-servers 3 \
  --expected-agents 3 \
  --namespace pme-demo
```


## Point d'entrée Traefik et accès administratifs

Le laboratoire réutilise le Traefik déjà installé par K3s. Le contrôleur et ses CRD sont créés de manière asynchrone après le démarrage du serveur K3s ; le script attend leur disponibilité (jusqu'à cinq minutes) avant d'appliquer les Ingress et les middlewares. La boutique et OIDC utilisent le même hôte du port 18765 : `/` vers le build React statique servi par le conteneur frontend, `/api` vers FastAPI avec `stripPrefix`, `/realms/pme` + `/resources` vers Keycloak. Le callback iframe `/silent-check-sso.html` est publié sur un Ingress séparé à chemin exact avec l'en-tête `X-Frame-Options: SAMEORIGIN` ; les autres routes conservent `DENY`. Le port 8081 garde la console Keycloak en accès privé ; Grafana et Prometheus restent également privés. Le chemin Keycloak `/admin` n'est pas routé par l'Ingress public.

Dans Codespaces, le TLS navigateur est terminé par l'infrastructure GitHub avant le port-forward HTTP vers l'entrypoint `web` de Traefik. La variante auto-hébergée avec certificat présenté par Traefik est décrite dans [docs/38-traefik-entree-publique.md](38-traefik-entree-publique.md) et son overlay `deploy/k8s/overlays/edge-production`.

Le port privé `18765` est le défaut retenu après un test réel dans le Codespace de recette du 8 décembre 2026 : le tunnel sur `8443` renvoyait une 404 de la passerelle Codespaces alors que `18765` servait correctement un endpoint de test. `18765` n'est pas un port réservé ou garanti par GitHub ; `PME_EDGE_PORT` permet de choisir une autre valeur si le tunnel de cet environnement rencontre à son tour une collision ou une erreur.

Après le démarrage, l'URL de la boutique affichée par le script est celle du port 18765 par défaut. Le port `5173` reste réservé au mode Compose/Vite direct : le laboratoire K3d ne démarre pas de port-forward direct vers ce port. La boutique, l'API et OIDC doivent tous être ouverts depuis l'hôte Traefik `18765`. Dans K3d, l'image `frontend/Dockerfile.k8s` compile React pendant la construction de l'image puis sert `dist/` avec un serveur Node minimal ; le serveur Vite de développement du `frontend/Dockerfile` reste réservé à Compose sur le port 5173. Les paramètres Keycloak, l'origine frontend et la base API sont injectés par `/runtime-config.js` au démarrage, pour suivre l'URL transférée du Codespace sans reconstruire le bundle. Le contrôle final du script vérifie aussi que les bundles JS/CSS répondent correctement à travers Traefik et qu'aucune URL interne de développement Vite (`/@fs/...`) n'est publiée. Les ports `8000`, `8081`, `3000` et `9090` restent des accès privés de diagnostic et d'administration.



### Reprise après arrêt ou fermeture du Codespace

L'arrêt du Codespace interrompt les processus du terminal, notamment les `kubectl port-forward`. À la réouverture, synchroniser d'abord la branche de travail, puis relancer le laboratoire depuis la racine du dépôt :

```bash
git switch develop
git pull --ff-only origin develop
bash scripts/k8s-demo.sh
```

Le script redémarre le cluster K3d existant lorsqu'il est encore présent dans le moteur Docker ; sinon, il crée le cluster local prévu. Il reconstruit les images depuis la branche courante, réapplique les ressources de manière déclarative et recrée les port-forwards, dont l'entrée Traefik sur `18765` par défaut. Il ne supprime pas volontairement le cluster ni ses volumes. Ne pas exécuter `k3d cluster delete` pour une simple reprise.

Le transfert navigateur du port Traefik est configuré en visibilité `Private`. Le Dev Container annonce ce port via `forwardPorts`, mais le processus d'écoute n'existe qu'après le lancement réussi du script. Le port `5173` peut apparaître dans les outils Codespaces pour le workflow Compose ; ne pas l'utiliser comme URL de la boutique K3d, car il ne représente pas l'origine publique configurée pour OIDC.

## Ancien cluster mono-serveur

L'ancien `pme-demo` était créé avec un seul serveur et sans etcd embarqué. K3d ne peut pas convertir ce datastore SQLite en cluster etcd multi-serveurs en ajoutant des serveurs à chaud.

La nouvelle version du script **ne supprime jamais automatiquement** un cluster existant dont la topologie ne correspond pas. Il affiche une erreur et demande une recréation explicite. Avant cette opération, sauvegarder les données locales qui doivent être conservées : la suppression du cluster supprime ses volumes locaux.

Après vérification et sauvegarde des données de démonstration, la migration s'effectue volontairement :

```bash
bash scripts/k8s-demo.sh stop
.local/bin/k3d cluster delete pme-demo
bash scripts/k8s-demo.sh
```

Le seed applicatif recrée les données de démonstration après le déploiement. Ne pas utiliser cette procédure sur un cluster hébergé ou sur un contexte Kubernetes qui ne serait pas le laboratoire local.

## Exécution CI

Le runner GitHub hébergé exécute le même script et conserve les trois serveurs etcd, mais réduit le nombre d'agents à un via `PME_K3D_AGENTS=1` pour respecter ses ressources. Dans le Codespace, le défaut reste trois agents. Le test CI valide le control plane multi-serveurs, le déploiement applicatif et les contrôles de supervision ; seule la recette locale complète vérifie les trois agents.

## Capacité nécessaire

La documentation K3d recommande au moins deux cœurs CPU et 4 Gio de mémoire pour un cluster multi-serveurs seul. Cette recommandation ne couvre pas tous les services du projet. Avant la recette complète, vérifier les ressources du moteur Docker et fermer les conteneurs inutiles. Si le Codespace n'a pas assez de mémoire, augmenter ses ressources ou réduire temporairement les services démarrés ; ne pas supprimer arbitrairement les limites mémoire des conteneurs.



## Exercice de panne réversible du control plane

Après un déploiement réussi, lancer :

```bash
bash scripts/test_k3d_control_plane_failover.sh
```

Le script :
1. vérifie que le contexte est exactement `k3d-pme-demo` et que le quorum etcd est sain ;
2. arrête uniquement le serveur secondaire `k3d-pme-demo-server-2` (jamais le premier serveur d'initialisation) ;
3. vérifie que l'API Kubernetes reste joignable et que le contrôle etcd reste `ok` ;
4. redémarre systématiquement le conteneur, même en cas d'interruption ;
5. attend son retour à `Ready` puis vérifie de nouveau le quorum.

Ne jamais arrêter deux serveurs simultanément : avec trois membres etcd, deux membres sont nécessaires pour conserver le quorum. Ce test prouve la tolérance à la perte d'un conteneur serveur dans le même hôte, pas à la perte de l'hôte Codespaces ni d'une machine physique indépendante. Le script refuse tout contexte autre que le cluster local attendu.
