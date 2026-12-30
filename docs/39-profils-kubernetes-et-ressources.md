# Profils Kubernetes locaux et maîtrise des ressources

## Objectif

Le lancement Kubernetes doit laisser des ressources disponibles pour macOS et les autres applications. Le profil local est le réglage par défaut ; ses demandes et plafonds sont réduits pour un Mac Intel de 8 Gio. Les images de supervision sont publiées en multi-architecture depuis CI et récupérées par le cluster, afin d'éviter de compiler Prometheus ou postgres-exporter sur le Mac. Le laboratoire multi-nœuds reste disponible à la demande pour les démonstrations d'etcd et de répartition.

Les deux profils déploient la même application et les mêmes composants métier. Le profil local réduit uniquement la topologie du cluster et le nombre de réplicas applicatifs ; il ne remplace pas Kubernetes par Docker Compose.

## Prérequis et lancement selon le système

Le même script `scripts/k8s-demo.sh` est utilisé sur macOS et Linux. Il détecte l'OS et l'architecture du poste pour installer localement la version correspondante de `kubectl` et de `k3d`, puis vérifie leurs SHA-256 avant installation.

| Poste | Plateforme détectée | Binaires téléchargés |
|---|---|---|
| Mac Intel | `darwin/amd64` | `kubectl` macOS AMD64 et `k3d-darwin-amd64` |
| Mac Apple Silicon (M1/M2/M3/M4…) | `darwin/arm64` | `kubectl` macOS ARM64 et `k3d-darwin-arm64` |
| Linux Intel/AMD | `linux/amd64` | `kubectl` Linux AMD64 et `k3d-linux-amd64` |
| Linux ARM64 / Ubuntu WSL2 ARM64 | `linux/arm64` | `kubectl` Linux ARM64 et `k3d-linux-arm64` |

### macOS — Intel et Apple Silicon

1. Installer Docker Desktop depuis la [documentation officielle Docker Desktop pour Mac](https://docs.docker.com/desktop/setup/install/mac-install/), en choisissant la variante Intel ou Apple Silicon adaptée.
2. Démarrer Docker Desktop et attendre que le moteur soit opérationnel.
3. Vérifier les prérequis locaux :

```bash
xcode-select --install
docker version
docker info
git --version
curl --version
python3 --version
openssl version
uname -m
```

`xcode-select --install` installe les outils de ligne de commande Apple si nécessaire. Bash, curl, awk et shasum sont utilisés par les scripts ; aucune installation globale de `kubectl` ou de `k3d` via Homebrew n'est nécessaire, car le script gère leurs binaires locaux dans `.local/bin`. Le Bash système de macOS suffit : le script n'utilise pas les tableaux associatifs de Bash 4+. Si `python3` est absent, l'installer avec `brew install python@3.12` ou depuis python.org.

4. Cloner le dépôt dans le système de fichiers du Mac, par exemple :

```bash
mkdir -p ~/Developer
cd ~/Developer
git clone https://github.com/ramsses-tining/petite-maison-epouvante.git
cd petite-maison-epouvante
git switch develop
```

5. Lancer le profil Kubernetes local :

```bash
bash scripts/k8s-demo.sh
```

Sur macOS, le profil local active cert-manager et expose la boutique sur `https://localhost:18443` ; `http://localhost:18765` redirige vers HTTPS. Après le premier déploiement, installer la CA locale dans le trousseau système avec `bash scripts/trust-local-ca-macos.sh`, puis redémarrer le navigateur. Grafana reste sur `http://localhost:3000`, Prometheus sur `http://localhost:9090`, l'API directe sur `http://localhost:8000/docs` et la console Keycloak sur `http://localhost:8081/admin/`, tous sur des port-forwards locaux. Codespaces continue d'utiliser son certificat TLS public géré par GitHub et ne demande pas l'import de cette CA.

### Linux et Windows avec WSL2

Sur Linux, installer Docker Engine et le plugin Compose, puis lancer les mêmes commandes de vérification et de lancement. Sur Windows, lancer le script depuis Ubuntu/WSL2 avec l'intégration Docker Desktop activée ; PowerShell et Git Bash ne sont pas des environnements d'exécution pris en charge par ce script.

Sur Linux, après le premier démarrage, ajouter la CA au magasin système puis le mettre à jour :

```bash
sudo install -m 0644 .local/pki/pme-local-root-ca.crt /usr/local/share/ca-certificates/pme-local-root-ca.crt
sudo update-ca-certificates
```

Dans WSL2, cette confiance est installée dans le magasin Ubuntu ; le navigateur exécuté côté Windows utilise son propre magasin de certificats. Firefox peut nécessiter un import distinct.

### Architecture des images de conteneurs

Les binaires clients sont adaptés à macOS ou Linux, mais les nœuds K3s restent des conteneurs Linux fournis par Docker Desktop (sur Mac) ou Docker Engine (sur Linux). K3d n'exécute pas de nœud Kubernetes macOS natif.

Les images multi-plateformes doivent fournir la variante `linux/arm64` sur Apple Silicon et `linux/amd64` sur Mac Intel. Docker sélectionne la plateforme de l'hôte pendant la construction et le téléchargement. Les bases Node et K3s utilisées dans le dépôt publient des variantes ARM64 et AMD64 ; la prise en charge macOS doit néanmoins être confirmée par le build et la recette de démarrage sur le Mac cible, car les runners CI Linux ne constituent pas une validation d'exécution native macOS.

### Ressources Docker Desktop sur Mac

Pour le MacBook Pro Intel du laboratoire (8 Gio de RAM, 8 processeurs logiques), commencer avec les valeurs suivantes dans **Settings → Resources** :

| Ressource Docker Desktop | Réglage initial |
|---|---:|
| CPU | 2 |
| Memory | 4 Gio |
| Swap | 1 Gio |

Cela limite Docker à deux processeurs logiques et laisse environ 4 Gio de mémoire à macOS et aux autres applications. Une fois la pile stable, essayer une baisse à 3,5 Gio de mémoire Docker, puis conserver ce réglage uniquement si aucun Pod ne redémarre avec `OOMKilled` et si Grafana/Keycloak restent réactifs. Ne pas augmenter le nombre de CPU pour accélérer une compilation ; effectuer les builds initiaux seuls, quand le Mac est disponible.

Le profil local crée un seul nœud K3s et conserve toute la pile PME. Les limites Kubernetes plafonnent les pics de chaque conteneur ; elles ne réservent pas en permanence toutes ces ressources. Docker Desktop conserve son propre budget global, afin que le reste du Mac demeure utilisable.

La valeur exacte dépend de la mémoire et du nombre de cœurs du Mac ; ne pas appliquer un réglage WSL2 ou Windows à macOS. Pour connaître le matériel :

```bash
sysctl -n hw.memsize
sysctl -n hw.ncpu
uname -m
```

Après lancement, contrôler la consommation réelle avec `docker stats --no-stream` et `kubectl --context k3d-pme-local -n pme-demo top pods` lorsque Metrics Server est disponible.

Pour mettre le cluster en pause sans supprimer les données :

```bash
bash scripts/k8s-demo.sh stop
```

## Profil local — recommandé pour le travail quotidien

Depuis un terminal macOS, Linux ou Ubuntu/WSL2, à la racine du dépôt :

```bash
bash scripts/k8s-demo.sh
```

Sur un terminal macOS hors Codespaces, le script sélectionne l'overlay `local-https` : il installe cert-manager `v1.22.0` avec vérification SHA-256, prépare une CA locale privée, émet le certificat serveur pour `localhost` (SAN DNS et loopback) et configure Traefik en HTTPS sur `18443`. L'entrée HTTP `18765` redirige vers HTTPS. La CA doit être approuvée une seule fois sur ce Mac avec `bash scripts/trust-local-ca-macos.sh` ; elle n'est pas publiquement approuvée et sa clé privée ne doit jamais être partagée. Les détails et limites figurent dans [la documentation HTTPS Traefik](38-traefik-entree-publique.md#4-https-local-macos-avec-cert-manager).

Dans Codespaces, le même script garde l'overlay HTTP local du cluster derrière le transfert HTTPS géré par GitHub : il ne déploie pas cert-manager pour ce chemin et ne demande pas d'import de CA. Le profil multi-nœuds continue d'utiliser le parcours de recette HTTP interne.

Le script crée ou réutilise le cluster `pme-local` avec :

- 1 seul serveur K3s utilisant SQLite ; le serveur reste planifiable et exécute aussi les workloads ;
- 1 replica pour l'API, le frontend, le relais Outbox et le consommateur Kafka ;
- PostgreSQL, Keycloak, Kafka, Prometheus, Grafana, Postgres Exporter et Traefik conservés.

Le control plane local et le stockage SQLite sont concentrés sur un seul nœud : ils ne sont pas hautement disponibles et ne revendiquent aucun quorum etcd. Le serveur K3s reste planifiable par défaut ; le profil n'a donc pas besoin d'un conteneur agent supplémentaire. Voir la [documentation officielle K3s sur la planification des workloads sur les serveurs](https://docs.k3s.io/datastore/ha). Les données persistantes restent dans les volumes Kubernetes du cluster local. Le script ne supprime pas les volumes ni un autre cluster.

Au premier démarrage, Keycloak exécute l'augmentation Quarkus et importe le realm PME. Cette initialisation à froid peut dépasser cinq minutes sur un poste limité à 2 CPU et 4 Gio de mémoire Docker. Le profil local accorde désormais jusqu'à 15 minutes à la sonde de démarrage, 16 minutes au rollout Keycloak et 20 minutes aux Jobs de configuration OIDC et de création des utilisateurs. Ces délais ne relèvent pas les limites CPU/mémoire des conteneurs. Lors d'une relance, Keycloak n'est redémarré que si son URL publique ou son URL d'administration a changé.

Le script n'annonce pas le laboratoire comme prêt avant la création idempotente du catalogue et des stocks (`python -m app.seed_demo`) puis les contrôles HTTP du catalogue. Le bilan attendu est de six ouvrages, deux magasins et douze lignes de stock ; les quantités déjà modifiées restent préservées.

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
| Local | 1 nœud (serveur + workloads) | 1 | 230m CPU | 1 080 MiB |
| Multi-nœuds | 6 (3 serveurs + 3 agents) | 2 | 1,325 CPU | 2 096 MiB |

Le profil local réduit de 6 à 1 le nombre de conteneurs de nœuds K3d et conserve un seul replica par service stateless. Les requests permanentes passent de 1,075 CPU / 1 712 MiB à 230m CPU / 1 080 MiB (environ 79 % de CPU demandé et 37 % de mémoire demandée en moins). Les cinq Jobs de préparation ajoutent au plus 50m CPU / 160 MiB de requests lorsqu'ils s'exécutent. Les limites cumulées sont plafonnées à 1 550m CPU / 2 560 MiB pour les workloads permanents et 1 800m CPU / 2 880 MiB lorsque les cinq Jobs sont présents. Le budget statique est contrôlé par `scripts/check_k3s_local_resources.py`. Ces valeurs sont des demandes et plafonds Kubernetes, pas une mesure de consommation réelle ; elles n'incluent pas le processus K3s, containerd, le système hôte ni les compilations.

Les `limits` Kubernetes sont des plafonds pour les conteneurs, pas une réservation permanente. Une limite mémoire élevée ne signifie pas que le conteneur utilise en continu toute cette mémoire.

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

## Réglage WSL2 / Docker Desktop sous Windows

Ne fixe pas arbitrairement une limite de mémoire ou de CPU dans `%UserProfile%\\.wslconfig` : la valeur appropriée dépend de la RAM physique et des processeurs de la machine, et Windows doit conserver suffisamment de ressources. Le moteur WSL2 de Docker Desktop utilise une allocation dynamique ; un plafonnement WSL peut être ajouté après vérification des caractéristiques du poste. Sur macOS, régler les ressources directement dans Docker Desktop comme indiqué plus haut ; le fichier `.wslconfig` ne s'applique pas.

Le dépôt ne lance pas automatiquement un deuxième cluster et ne démarre pas `bootstrap-k8s-demo.sh` comme service. Ce second script est appelé une fois par le script principal pour préparer les Secrets et ConfigMaps Kubernetes ; il n'ajoute aucun nœud ni processus permanent.
