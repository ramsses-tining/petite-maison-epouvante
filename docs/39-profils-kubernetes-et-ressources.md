# Profils Kubernetes locaux et maîtrise des ressources

## Objectif

Le lancement Kubernetes doit laisser des ressources disponibles pour macOS et les autres applications. Le profil local est le réglage par défaut ; ses demandes et plafonds sont réduits spécifiquement pour une machine de 8 Gio. Le laboratoire multi-nœuds reste disponible à la demande pour les démonstrations d'etcd et de répartition.

Les deux profils déploient la même application et les mêmes composants métier. Le profil local réduit uniquement la topologie du cluster et le nombre de réplicas applicatifs ; il ne remplace pas Kubernetes par Docker Compose.

## Profil local — recommandé pour le travail quotidien

Depuis le Terminal macOS, Linux ou Ubuntu/WSL2, à la racine du dépôt :

```bash
bash scripts/k8s-demo.sh
```

Le script crée ou réutilise le cluster `pme-local` avec :

- 1 seul serveur K3s utilisant SQLite ; le serveur reste planifiable et exécute aussi les workloads ;
- 1 replica pour l'API, le frontend, le relais Outbox et le consommateur Kafka ;
- PostgreSQL, Keycloak, Kafka, Prometheus, Grafana, Postgres Exporter et Traefik conservés.

Le control plane local et le stockage SQLite sont concentrés sur un seul nœud : ils ne sont pas hautement disponibles et ne revendiquent aucun quorum etcd. Le serveur K3s reste planifiable par défaut ; le profil n'a donc pas besoin d'un conteneur agent supplémentaire. Voir la [documentation officielle K3s sur la planification des workloads sur les serveurs](https://docs.k3s.io/datastore/ha). Les données persistantes restent dans les volumes Kubernetes du cluster local. Le script ne supprime pas les volumes ni un autre cluster.

## Profil multi-nœuds — recette et soutenance

Pour démontrer le control plane etcd et le placement de plusieurs réplicas :

```bash
PME_K8S_PROFILE=multi-node bash scripts/k8s-demo.sh
```

Ce profil utilise par défaut 3 serveurs K3s/etcd et 3 agents, et deux réplicas pour l'API, le frontend et les workers stateless. La CI utilise explicitement ce profil afin de continuer à tester le quorum etcd et le scénario de perte d'un serveur.

Le profil multi-nœuds reste une simulation sur un seul hôte Docker : il ne représente pas trois machines physiques.

## Différence de ressources déclarées

Les valeurs ci-dessous sont calculées à partir des `requests` et `limits` des manifests applicatifs. Elles ne représentent pas une consommation mesurée en direct sur le poste.

| Profil | Nœuds K3d | Réplicas stateless | CPU demandé | Mémoire demandée |
|---|---:|---:|---:|---:|
| Local | 1 nœud (serveur + workloads) | 1 | 460m CPU | 1 232 MiB |
| Multi-nœuds | 6 (3 serveurs + 3 agents) | 2 | 1,325 CPU | 2 096 MiB |

Le profil local réduit de 6 à 1 le nombre de conteneurs de nœuds K3d et conserve un seul replica par service stateless. Les requests permanentes passent de 1,075 CPU / 1 712 MiB à 460m CPU / 1 232 MiB (environ 57 % de CPU demandé et 28 % de mémoire demandée en moins). Les cinq Jobs de préparation ajoutent au plus 50m CPU / 160 MiB de requests lorsqu'ils s'exécutent. Le budget statique est contrôlé par `scripts/check_k3s_local_resources.py`. Ces valeurs sont des demandes Kubernetes, pas une mesure de consommation réelle ; elles n'incluent pas le processus K3s, containerd, le système hôte ni les compilations.

Les `limits` Kubernetes sont des plafonds pour les conteneurs, pas une réservation permanente. Une limite mémoire élevée ne signifie pas que le conteneur utilise en continu toute cette mémoire.

## Allocation conseillée sur un Mac Intel avec 8 Gio de RAM

Dans Docker Desktop, ouvre **Settings → Resources** et commence avec :

| Ressource Docker Desktop | Valeur de départ |
|---|---:|
| CPU | 2 (sur les 8 processeurs logiques reportés par ce Mac) |
| Memory | 4 Gio pour le premier démarrage |
| Swap | 1 Gio |

Cela laisse environ 4 Gio de RAM à macOS et aux autres applications, tout en limitant Docker à deux processeurs logiques. Après un premier démarrage stable et une mesure réelle de la consommation, essayer de réduire la mémoire Docker à 3,5 Gio pour laisser davantage de marge à macOS. Les deux cœurs attribués à Docker sont un plafond global : les Pods partagent ce budget, ils ne disposent pas chacun de deux cœurs. Au repos, ils ne consomment pas automatiquement tout ce budget.

Le premier build des images peut provoquer un pic temporaire. Ferme les applications très gourmandes uniquement pendant cette étape. Si un Pod redémarre avec `OOMKilled` ou si le Mac manque de mémoire, conserve 4 Gio et mesure les conteneurs avant tout autre changement ; ne monte pas le nombre de CPU. Le réglage final doit être validé avec `docker stats --no-stream` et les événements Kubernetes après le premier démarrage.

Pour réduire encore la charge lorsque le laboratoire n'est pas utilisé, arrête-le sans supprimer les volumes :

```bash
bash scripts/k8s-demo.sh stop
```

Le redémarrage réutilise le cluster et ses données.

## Démarrages suivants et images Docker

Au premier lancement, les images API et frontend sont construites puis importées dans K3d. Aux démarrages suivants, le script compare l'empreinte Git de chaque dossier source avec celle enregistrée dans l'image :

- si le dossier est inchangé et que l'image correspondante est déjà présente dans containerd, la compilation et l'import sont ignorés ;
- si le code du dossier a changé ou si le cluster ne possède pas encore l'image, le script reconstruit et/ou importe l'image ;
- si le dossier contient des modifications locales non commitées, l'image est reconstruite pour ne pas masquer les changements.

Cela évite de relancer inutilement les compilations Docker, notamment celle du frontend, à chaque réouverture du cluster.

Pour reconstruire volontairement les deux images malgré une empreinte inchangée :

```bash
PME_FORCE_IMAGE_REBUILD=true bash scripts/k8s-demo.sh
```


## Ne pas lancer deux environnements en même temps

`scripts/dev-up.sh` est une autre voie de lancement : il démarre une pile complète avec Docker Compose. Ce n'est pas le script appelé par Kubernetes et il ne sert pas au profil K3d.

Pour travailler avec Kubernetes localement, lance uniquement :

```bash
bash scripts/k8s-demo.sh
```

Ne lance pas `scripts/dev-up.sh` en parallèle : Compose démarrerait une deuxième copie de l'API, du frontend, de PostgreSQL, de Keycloak et des composants d'observabilité, ce qui ferait double emploi et augmenterait la consommation CPU/mémoire.

Le script `scripts/bootstrap-k8s-demo.sh`, lui, est appelé une seule fois par `k8s-demo.sh` pour préparer les Secrets et ConfigMaps Kubernetes. Il ne démarre pas une deuxième pile applicative.

## Arrêter proprement le laboratoire

```bash
bash scripts/k8s-demo.sh stop
```

Cette commande arrête le cluster K3d sélectionné et les port-forward, sans supprimer les PVC ni les données. Le démarrage suivant réutilise le cluster.

## Vérifier l'état réel et les ressources

```bash
bash scripts/k8s-demo.sh status
kubectl --context k3d-pme-local -n pme-demo get pods -o wide
kubectl --context k3d-pme-local -n pme-demo top pods
kubectl --context k3d-pme-local top nodes
docker stats --no-stream
```

`kubectl top` dépend de Metrics Server et peut ne pas être disponible immédiatement après la création du cluster. `docker stats` permet de comparer la mémoire et le CPU réellement utilisés par les conteneurs K3d.

## Réglage WSL2 / Docker Desktop

Ne fixe pas arbitrairement une limite de mémoire ou de CPU dans `%UserProfile%\\.wslconfig` : la valeur appropriée dépend de la RAM physique et des processeurs de la machine, et Windows doit conserver suffisamment de ressources. Le moteur WSL2 de Docker Desktop utilise une allocation dynamique ; un plafonnement WSL peut être ajouté après vérification des caractéristiques du poste.

Le dépôt ne lance pas automatiquement un deuxième cluster et ne démarre pas `bootstrap-k8s-demo.sh` comme service. Ce second script est appelé une fois par le script principal pour préparer les Secrets et ConfigMaps Kubernetes ; il n'ajoute aucun nœud ni processus permanent.
