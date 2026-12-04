# Manifests Kubernetes avec Kustomize — laboratoire mono-nœud

Date : 4 décembre 2026  
Statut : manifests validés statiquement par la CI ; orchestrateur disponible pour déployer le laboratoire local K3d dans Codespaces.  
Périmètre : API, frontend, PostgreSQL, Keycloak, Kafka, Outbox, audit, Prometheus et Grafana.

## 1. La règle pour notre projet CESI

**Le Codespace reste l'environnement principal pour développer avec Docker Compose.** Pour la boutique en mode développement, la commande reste :

```bash
bash scripts/dev-up.sh
```

Pour démarrer le laboratoire Kubernetes local complet en une seule commande :

```bash
bash scripts/k8s-demo.sh
```

Ce second parcours crée ou réutilise un cluster K3d dans Docker-in-Docker, applique les manifests, attend les services et Jobs, vérifie le catalogue et les stocks, puis lance les port-forward vers les interfaces. Le laboratoire Kubernetes est séparé du cycle Compose quotidien afin de ne consommer ses ressources que lorsque tu en as besoin. La CI valide la configuration mais ne crée pas de cluster dans GitHub Actions.

Aucune VM, aucun VPS, aucun service Kubernetes hébergé, aucune adresse IP payante et aucun stockage cloud ne sont requis ni créés par cette évolution.

## 2. Périmètre volontairement limité

L'overlay `deploy/k8s/overlays/demo` décrit une seule instance de chaque composant :

- PostgreSQL : un StatefulSet, un PVC de 2 Gio monté sur `/var/lib/postgresql` (même répertoire de données que Compose) ;
- Keycloak : un StatefulSet, une instance en mode développement avec H2 local ;
- Kafka : un broker KRaft combiné contrôleur/broker et un PVC local de 1 Gio ;
- API, frontend, relais Outbox et consommateur d'audit : un replica chacun ;
- Prometheus et Grafana : une instance chacun ;
- postgres_exporter : collecte les métriques PostgreSQL avec un compte dédié en lecture seule ; un Job crée/actualise ce rôle, et le mot de passe est monté depuis un Secret Kubernetes en fichier non modifiable (pas en argument ni variable d'environnement) ;
- Prometheus charge les alertes PME et scrappe les jobs `fastapi`, `postgres`, `keycloak` et `kafka-order-audit-consumer`, avec les mêmes labels que le dashboard Grafana.

Il n'y a pas d'Ingress, de LoadBalancer, de DNS, de TLS géré par Kubernetes ni de réplication multi-nœuds. Les services restent de type ClusterIP et l'accès de laboratoire se fait par `kubectl port-forward`.

Ce profil **n'est pas une architecture HA et n'est pas une configuration de production**. La perte du nœud ou du disque local peut entraîner la perte des données persistées. Keycloak utilise `start-dev` et une base H2, comme le profil Compose actuel. Le frontend utilise le serveur Vite de développement. Kafka fonctionne avec un seul broker et un facteur de réplication de 1.

## 3. Images versionnées utilisées

Les images PME sont celles de la release stable `v0.1.0`, construites en multi-architecture et publiées sur GHCR avec SBOM et attestations de provenance. Les manifests contiennent le tag lisible et le digest OCI immuable.

| Composant | Référence immuable |
|---|---|
| API | `ghcr.io/ramsses-tining/petite-maison-epouvante-api:v0.1.0@sha256:34a62ddfb31d601f33706b2a8baede5afe378c4eca3dee673642dc3f8a01b669` |
| Frontend | `ghcr.io/ramsses-tining/petite-maison-epouvante-frontend:v0.1.0@sha256:58cb82758c072c2ccc06bd82a2e51e34b3cb7ac81f8c8bcab9353f99ea56bb37` |
| PostgreSQL | `ghcr.io/ramsses-tining/petite-maison-epouvante-postgres:v0.1.0@sha256:bf5df3e0fde0eb76f6f783bcfbbcd035446ab9d30af17bd8f0ca0a6446ebc6bd` |
| Keycloak | `ghcr.io/ramsses-tining/petite-maison-epouvante-keycloak:v0.1.0@sha256:6b8faa2616c7fb5858e10602573c07684b3e6631b48015434be18d8954894fc2` |
| Grafana | `ghcr.io/ramsses-tining/petite-maison-epouvante-grafana:v0.1.0@sha256:97f033f2ceccb607a0a4948cb71dab0452ae2ad4c4e88d1fa4f857b8e911d907` |
| Kafka Native | `apache/kafka-native:4.4.0@sha256:11fde816adf384402de9f3e57aeaf2c3722ba0671610247817688d07441714b4` |
| Prometheus | `prom/prometheus:v3.17.0-rc.0-distroless@sha256:da26584adac20ff4bfbff6a8ccc73f4baf7f5651ae02ab76a7dd391d244e3a3a` |

Kafka et Prometheus sont des images amont épinglées par digest ; les images applicatives PME sont issues de la CD de release. Aucun tag `latest` ou tag mobile de branche n'est utilisé.

## 4. Structure

```text
deploy/k8s/
├── base/
│   ├── kustomization.yaml
│   ├── namespace.yaml
│   ├── configmap.yaml
│   ├── postgres.yaml
│   ├── keycloak.yaml
│   ├── kafka.yaml
│   ├── application.yaml
│   ├── workers-jobs.yaml
│   └── monitoring.yaml
└── overlays/
    └── demo/
        └── kustomization.yaml
```

Le namespace est `pme-demo`. Les valeurs publiques qui dépendent du Codespace, le realm Keycloak, le dashboard Grafana et les mots de passe ne sont pas stockés dans Git.

## 5. Préparer un laboratoire local existant

Le chemin recommandé est désormais le script orchestrateur. Par défaut, il crée/réutilise un cluster k3d dédié nommé pme-demo, avec une version fixe de k3d et une image K3s versionnée. Il vérifie le moteur Docker avant toute création de cluster.

```bash
bash scripts/k8s-demo.sh
```

Pour utiliser à la place un cluster local déjà existant, sélectionne explicitement son contexte :

```bash
PME_KUBE_CONTEXT=kind-mon-cluster bash scripts/k8s-demo.sh
```

Les contextes distants comme production-eks sont refusés. Le script ne modifie pas le contexte courant de kubectl lorsqu'il crée le cluster k3d dédié.

Le script crée ou met à jour dans ce cluster local :
- le namespace `pme-demo` ;
- un Secret généré aléatoirement pour PostgreSQL, Keycloak, Grafana et le compte dédié postgres_exporter ;
- la ConfigMap des URLs publiques ;
- la ConfigMap du realm Keycloak depuis `infra/keycloak/realm-pme.json` ;
- la ConfigMap des dashboards depuis `infra/observability/grafana/dashboards` ;
- la configuration Prometheus et ses règles d'alerte ;
- les scripts SQL d'initialisation du compte de métriques PostgreSQL.

Le script prépare également deux comptes métier dans le realm `pme` : `client-demo` avec le rôle `customer`, et `admin-demo` avec les rôles `customer` et `admin`. Leurs mots de passe sont générés localement et conservés dans `.local/k8s-demo-secrets.env`. Tu peux les lire avec :

```bash
grep -E '^(PME_CUSTOMER_PASSWORD|PME_ADMIN_PASSWORD)=' .local/k8s-demo-secrets.env
```

Le compte technique `admin` du realm `master` reste distinct : son mot de passe est `KEYCLOAK_ADMIN_PASSWORD` dans le même fichier. Le mot de passe Grafana est `GRAFANA_ADMIN_PASSWORD`. Le script affiche les commandes pour retrouver ces deux valeurs, sans les imprimer dans le terminal.

Les secrets sont conservés dans `.local/k8s-demo-secrets.env` avec des permissions Unix `0600`. Ce fichier est ignoré par Git. Ne le copie pas dans une issue ou une PR. Le script `bootstrap-k8s-demo.sh`, utilisé seul, prépare uniquement les Secrets et ConfigMaps. C'est l'orchestrateur `k8s-demo.sh` qui applique ensuite les manifests avec `kubectl apply -k`.

Le cluster k3d tourne dans Docker-in-Docker du Dev Container. Aucune VM ni ressource cloud n'est créée. La création du cluster garde le contexte courant de kubectl inchangé ; les commandes s'adressent explicitement au contexte `k3d-pme-demo`. À chaque lancement, l'orchestrateur supprime puis recrée les Jobs ponctuels (migrations, configuration OIDC, comptes, topics Kafka et rôle exporter). Ces tâches sont idempotentes : elles reprennent l'état existant et ne réinitialisent pas les stocks ni les comptes déjà présents. Le script attend les Jobs, les Deployments, puis les premières collectes Prometheus. Il vérifie que les quatre cibles métier sont en état `UP`, que `pg_up=1` et que les règles d'alerte sont chargées avant d'afficher les accès.

## 6. Construire et examiner les manifests

La CI utilise Kustomize `5.8.3` et Kubeconform `0.8.0`, téléchargés depuis leurs releases officielles et vérifiés par SHA-256. Kubeconform valide le rendu avec les schémas Kubernetes `1.32.0` en mode strict.

```bash
bash scripts/validate_kustomize.sh
```

Pour rendre les manifests manuellement avec une installation Kustomize déjà disponible :

```bash
kustomize build deploy/k8s/overlays/demo
```

Cette commande ne contacte aucun cluster et n'applique aucune ressource.

## 7. Commandes du laboratoire (uniquement si un cluster local existe)

Ces commandes restent disponibles pour diagnostiquer ou exécuter manuellement le laboratoire. Le script k8s-demo.sh les orchestre déjà automatiquement :

```bash
kubectl apply -k deploy/k8s/overlays/demo
kubectl -n pme-demo wait --for=condition=ready pod -l app.kubernetes.io/name=postgres --timeout=180s
kubectl -n pme-demo wait --for=condition=ready pod -l app.kubernetes.io/name=keycloak --timeout=300s
kubectl -n pme-demo wait --for=condition=ready pod -l app.kubernetes.io/name=kafka --timeout=300s
kubectl -n pme-demo wait --for=condition=complete job/pme-db-migrate --timeout=300s
kubectl -n pme-demo wait --for=condition=complete job/pme-keycloak-client-config --timeout=300s
kubectl -n pme-demo wait --for=condition=complete job/pme-kafka-init --timeout=300s
```

Les services restent de type ClusterIP et ne reçoivent aucun Ingress ou LoadBalancer. Le script lance les port-forward locaux, liés à `0.0.0.0` dans Codespaces pour permettre le transfert des ports privés configurés par le Dev Container. Pour les démarrer manuellement, dans des terminaux séparés :

```bash
kubectl -n pme-demo port-forward svc/frontend 5173:5173
kubectl -n pme-demo port-forward svc/keycloak 8081:8080
kubectl -n pme-demo port-forward svc/grafana 3000:3000
```

Les identifiants de démonstration Keycloak et Grafana sont générés dans `.local/k8s-demo-secrets.env`. Le compte Keycloak est `admin`. Ne partage jamais le fichier de secrets.

Pour mettre le cluster en pause sans supprimer les volumes ni les données :

```bash
bash scripts/k8s-demo.sh stop
```

Cette commande arrête aussi les port-forward. Elle ne supprime pas le cluster ni les volumes persistants. Pour consulter l'état du laboratoire, utilise bash scripts/k8s-demo.sh status. Pour supprimer délibérément toutes les données locales, la suppression du cluster k3d doit être faite explicitement avec k3d cluster delete pme-demo.

## 8. Validation CI et limites

La CI :
1. télécharge Kustomize à une version fixe ;
2. vérifie le SHA-256 de l'archive officielle ;
3. construit l'overlay `demo` ;
4. contrôle les schémas Kubernetes en mode strict et vérifie la présence des ressources attendues ;
5. vérifie que chaque image Kubernetes est référencée par tag et digest SHA-256 ;
6. vérifie explicitement que chaque PVC des StatefulSets PostgreSQL, Keycloak et Kafka est monté dans son conteneur, et que le chemin des données PostgreSQL correspond au volume Compose ;
7. passe les manifests dans le scan IaC Trivy du workflow Security (dont la vérification d'un système de fichiers racine en lecture seule et les volumes temporaires explicitement montés).

La CI ne lance pas les Pods et ne teste pas le comportement d'un cluster réel. La vérification d'intégration fonctionnelle de référence reste celle de Docker Compose, avec migrations, parcours OIDC/PKCE, Playwright, Kafka, Prometheus et Grafana.

Une vraie cible HA demanderait plusieurs domaines de panne indépendants, des stockages adaptés, des sauvegardes externes et des tests de restauration. Ce n'est pas le périmètre de cette PR et cela ne doit pas être acheté ni provisionné pour la présentation CESI actuelle.
