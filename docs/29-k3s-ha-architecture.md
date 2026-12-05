# Architecture cible K3s HA, PostgreSQL, Kafka et PRA

Date de cadrage : 5 décembre 2026  
Statut : proposition technique à valider avant tout provisionnement  
Issue de référence : [#102 — Cadrer l'architecture K3s HA](https://github.com/ramsses-tining/petite-maison-epouvante/issues/102)  
Implémentation future : [#93 — Déployer K3s HA](https://github.com/ramsses-tining/petite-maison-epouvante/issues/93)

## 1. Décision de périmètre

Docker Compose reste l'environnement de développement et d'intégration. Le Codespace dispose aussi d'un **seul laboratoire K3d multi-nœuds**, piloté par `scripts/k8s-demo.sh` : trois serveurs K3s/etcd et trois agents, tous conteneurisés sur le même hôte. Il ne s'agit pas d'un deuxième cluster ni d'une infrastructure permanente : `pme-demo` est le cluster unique utilisé pour la démonstration Kubernetes. Les trois zones sont des labels de laboratoire, pas trois domaines de panne physiques. Le profil de démonstration conserve PostgreSQL, Keycloak et Kafka en instances uniques ; les manifests CNPG/Strimzi ci-dessous décrivent la cible de réplication à valider séparément dans ce même cluster lorsque le stockage adapté est disponible.

La cible hébergée est un cluster K3s hautement disponible, avec :
- trois serveurs K3s utilisant l'etcd embarqué ;
- au moins trois nœuds de travail répartis entre des domaines de panne indépendants ;
- PostgreSQL géré par CloudNativePG, avec une instance primaire et deux réplicas ;
- Kafka géré par Strimzi, en KRaft, avec trois contrôleurs et trois brokers dans la cible HA ;
- une sauvegarde PostgreSQL vers un stockage objet extérieur au cluster ;
- des snapshots etcd copiés hors cluster et restaurables ;
- une supervision privée des applications, des bases, de Kafka, des volumes et des sauvegardes.

**Aucun cluster, fournisseur cloud, volume payant ou bucket ne doit être créé sur la seule base de ce document.** Le fournisseur, la région, le budget, le stockage, le nom de domaine et les objectifs RPO/RTO sont encore à valider.

## 2. Versions candidates vérifiées

Les versions ci-dessous forment une matrice de compatibilité candidate relevée le 4 décembre 2026. Elles ne sont pas encore déployées dans le dépôt. Les versions et images seront figées dans les manifests avec leurs digests OCI après le choix de l'hébergeur et une validation d'intégration.

| Composant | Version candidate | Motif |
|---|---:|---|
| K3s | `v1.36.7+k3s1` | Kubernetes `1.36.7`, version stable publiée le 2 décembre 2026 |
| Strimzi Operator | `1.3.1` | Version stable repérée ; Kubernetes 1.32 minimum |
| Apache Kafka hébergé | `4.3.2` | Version prise en charge par Strimzi 1.3.1 |
| CloudNativePG | `1.30.2` | Version stable ; la branche 1.30 prend officiellement en charge Kubernetes 1.34 à 1.36 |
| PostgreSQL | `18.7` | Version par défaut de CNPG 1.30.2 ; l'image de production devra être explicitement configurée et épinglée |
| Barman Cloud Plugin | `0.16.0` | Plugin officiel de sauvegarde objet, avec archivage WAL et restauration PITR |

### Pourquoi ne pas choisir K3s 1.37 tout de suite ?

K3s `v1.37.3+k3s1` est disponible, mais CNPG 1.30.x ne déclare Kubernetes 1.37 que comme testé, pas officiellement pris en charge. La branche 1.36 est donc le meilleur point de rencontre entre les versions candidates de K3s et CNPG. Strimzi 1.3.1 prend en charge Kubernetes 1.32 et supérieur.

Notre Compose local utilise actuellement Kafka Native 4.4.0. Pour éviter une différence inutile entre le broker local et la cible Strimzi, il faudra étudier son alignement sur Kafka 4.3.2 dans un lot distinct, après vérification de l'image amont, de son digest et des tests avec `kafka-python`. Ne pas remplacer l'image locale à l'aveugle.

## 3. Vue d'ensemble de la cible

```mermaid
flowchart TB
    Internet["Navigateurs"] --> Ingress["Ingress HTTPS · point d'entrée public"]
    Ingress --> Front["Frontend · 2 replicas"]
    Ingress --> Auth["Keycloak · 2 replicas"]
    Ingress --> API["FastAPI · 2 replicas"]

    API --> PG["PostgreSQL · CloudNativePG"]
    API --> Relay["Worker Outbox"]
    Relay --> Kafka["Kafka · Strimzi / KRaft"]
    Kafka --> Consumer["Consumer audit"]
    Consumer --> PG

    PG --> Backup["Barman Cloud · base backup + WAL"]
    K3s["K3s · 3 serveurs etcd"] --> Snap["Snapshots etcd hors cluster"]
    PG --> Metrics["Prometheus / Grafana privés"]
    Kafka --> Metrics
    API --> Metrics
```

Le navigateur n'accède jamais directement à PostgreSQL ou à Kafka. Kafka reste un transport interne d'événements asynchrones ; PostgreSQL reste la source de vérité des commandes et des stocks.

## 4. Topologie et domaines de panne

### 4.1 Control plane K3s

- Trois serveurs K3s avec etcd embarqué, idéalement placés sur trois hôtes physiques ou trois domaines de disponibilité indépendants.
- Une adresse stable d'enregistrement/API (VIP ou load balancer) devant les trois serveurs.
- SSD pour les données etcd ; le disque et les performances d'écriture ont un impact direct sur le control plane.
- Version K3s identique sur les trois serveurs et paramètres réseau/sécurité identiques.
- Réserver les nœuds control plane autant que possible ; toute tolérance permettant d'y planifier des Pods doit être explicitement documentée.

K3s demande au minimum trois serveurs pour un control plane HA avec etcd embarqué. Le quorum est une majorité : avec trois membres, le cluster tolère la perte d'un serveur, pas de deux. Une adresse d'enregistrement fixe est recommandée pour joindre les nœuds.

### Préflight du socle HA avant installation des opérateurs

Le dépôt fournit `scripts/preflight_k3s_ha.sh`, appelé automatiquement par les installateurs Strimzi/CNPG, les préflights Kafka/PostgreSQL et l'application des workers. Il est strictement en lecture seule et exige le contexte `PME_KUBE_CONTEXT`.

Il vérifie :
- API Kubernetes en version 1.36.x et endpoint `/readyz?verbose` avec le contrôle etcd à `ok` ;
- trois serveurs `pme.io/role=control-plane` Ready, portant trois valeurs distinctes de `topology.kubernetes.io/zone` ;
- trois agents `pme.io/role=worker` Ready et planifiables, couvrant les mêmes zones ;
- StorageClass `pme-ha-block` avec un provisionneur autre que `rancher.io/local-path`, `WaitForFirstConsumer`, `reclaimPolicy: Retain` et extension activée.

Le contrôle des labels confirme la topologie déclarée par Ansible, pas l'indépendance physique des zones. Cette dernière doit être confirmée auprès de l'hébergeur. La validation du préflight ne crée ni opérateur, ni PVC, ni ressource payante.

Le préflight `scripts/preflight_k3s_storage.sh` ajoute le contrôle du CSIDriver et de son enregistrement sur chacun des trois workers, avec une clé de topologie cohérente. Après la création des clusters CNPG et Strimzi, `scripts/verify_k3s_storage_runtime.sh` vérifie les neuf PVC/PV attendus. La procédure complète, y compris les limites de ces preuves, est dans [docs/35-stockage-csi-ha-et-recette.md](35-stockage-csi-ha-et-recette.md).


### 4.2 Nœuds de travail

Prévoir au moins trois nœuds de travail, répartis sur les mêmes domaines de panne indépendants :
- un broker Kafka par domaine ;
- une instance PostgreSQL par domaine ;
- répartition des replicas frontend, API et Keycloak sur les nœuds disponibles ;
- PVC distincts pour PostgreSQL et Kafka, avec capacité et performances adaptées à chaque service.

La cible finale peut ajouter un pool applicatif séparé si les mesures montrent une concurrence excessive entre les Pods métier, PostgreSQL et Kafka.

### 4.3 Dimensionnement initial à chiffrer

Les minima K3s publiés sont de 2 cœurs CPU / 2 Go RAM pour un serveur et 1 cœur / 512 Mo RAM pour un agent. Ces chiffres couvrent K3s, pas notre application, PostgreSQL, Kafka, Keycloak ou Prometheus.

Ils ne sont donc pas un dimensionnement pour le projet. Le dimensionnement réel doit partir des `requests` et `limits` Kubernetes, des volumes attendus, du débit Kafka et de mesures en charge. Pour établir une première enveloppe de devis, on peut comparer :
- trois serveurs K3s de 2 à 4 vCPU et 4 à 8 Go RAM chacun ;
- trois nœuds de travail de 4 à 8 vCPU et 16 Go RAM chacun ;
- SSD/NVMe pour etcd et volumes de données, avec IOPS documentées.

Cette enveloppe est une hypothèse de chiffrage, pas une garantie de capacité ni une prescription fournisseur. Elle devra être ajustée après le choix de la cible et un test de charge. Trois VM placées sur le même hôte physique ne constituent pas trois domaines de panne indépendants.

## 5. PostgreSQL avec CloudNativePG

La première tranche déclarative est suivie dans [docs/30-postgresql-ha-cloudnativepg.md](30-postgresql-ha-cloudnativepg.md) : CNPG 1.30.2, PostgreSQL 18.7, Barman Cloud Plugin 0.16.0, trois instances et procédure de restauration. Le déploiement réel reste conditionné au CSI bloc HA et au stockage objet.

### Topologie

- Un cluster CloudNativePG de trois instances : une primaire et deux réplicas.
- Répartition des trois Pods sur trois nœuds/domaines de panne différents.
- Services de lecture/écriture et lecture seule fournis par CNPG.
- Bascule automatique testée, reconnexion de l'API et de Keycloak vérifiée.
- Migrations Alembic exécutées par un Job unique et contrôlé avant le rollout applicatif.

Le mode de réplication (asynchrone ou synchrone) doit être choisi après définition du RPO. Une réplication synchrone peut réduire la perte de transactions confirmées, mais augmente les dépendances à la disponibilité et à la latence des réplicas. Ne pas annoncer un RPO nul sans le configurer et le tester.

### Stockage

Ne pas utiliser le provisionneur local-path par défaut de K3s comme stockage HA pour PostgreSQL ou Kafka. Un volume local reste lié au nœud qui héberge ses données ; la perte de ce nœud rend le volume inaccessible.

Comparer :
1. le stockage bloc CSI proposé par l'hébergeur, avec réplication et contraintes de zone clairement documentées ;
2. Longhorn, uniquement après mesure de son coût CPU/RAM, de son trafic réseau et de ses exigences disque.

Le choix dépendra du fournisseur. Chaque instance PostgreSQL doit disposer de son propre volume persistant ; la réplication PostgreSQL, et non le déplacement magique d'un volume local, assure la reprise de la base.

### Sauvegarde et restauration

Utiliser le Barman Cloud Plugin avec :
- des sauvegardes physiques de base ;
- l'archivage continu des WAL ;
- une politique de rétention ;
- une restauration complète et un test Point-In-Time Recovery (PITR) vers un namespace isolé.

Ne pas démarrer une nouvelle installation avec l'ancien bloc CNPG `barmanObjectStore` : la voie native est dépréciée au profit du plugin et doit disparaître dans une future version de CNPG. Le bucket S3-compatible et ses identifiants restent à sélectionner. Une sauvegarde n'est considérée comme validée qu'après un test de restauration.

## 6. Kafka avec Strimzi et KRaft

La première tranche déclarative est proposée dans [docs/31-kafka-ha-strimzi.md](31-kafka-ha-strimzi.md) et dans deploy/k3s/kafka-ha. Elle épingle Strimzi 1.3.1 et Kafka 4.3.2, sépare les trois contrôleurs des trois brokers, définit TLS/SCRAM/ACL, les topics répliqués et les exports Prometheus. La CI valide la structure et les références d'images ; aucun cluster Kafka n'est encore déployé.

### Topologie HA

- Strimzi Operator avec version explicitement épinglée.
- Un pool de trois contrôleurs KRaft, rôle `controller` uniquement.
- Un pool de trois brokers, rôle `broker` uniquement.
- Chaque broker dans un domaine de panne distinct, avec un PVC persistant.
- Topics critiques avec facteur de réplication 3, `min.insync.replicas=2` et producteurs `acks=all`.
- Topics gérés et versionnés via les ressources `KafkaTopic` Strimzi.
- Aucun listener broker, contrôleur ou endpoint d'administration exposé publiquement.

La séparation des rôles contrôleur/broker est la cible HA. Pour un laboratoire aux ressources limitées, Strimzi permet un pool à rôles combinés ; ce compromis réduit le nombre de Pods, mais ne doit pas être présenté comme la topologie cible de production.

### Sécurité

- Listener interne TLS uniquement.
- Authentification SCRAM-SHA-512 au-dessus de TLS comme premier choix à valider.
- Ressources `KafkaUser` et ACL minimales par topic et consumer group.
- Secrets hors Git, rotation documentée.
- NetworkPolicies en deny-by-default, avec autorisations explicites entre l'API, le relais, les consommateurs et Kafka.

### Flux applicatif déjà livré

Les PR #107 et #109 ont livré dans `develop` :
- l'Outbox transactionnelle ;
- le relais Outbox ;
- le consommateur d'audit idempotent ;
- les retries bornés et la DLQ ;
- le test d'intégration de reprise, de doublon et de DLQ.

La livraison Kafka de départ garantit une livraison au moins une fois avec un traitement d'audit idempotent. Aucun exactly-once global entre PostgreSQL et Kafka n'est annoncé.

### Observabilité et reprise

Ajouter, côté cible hébergée :
- métriques des brokers et contrôleurs ;
- état KRaft, ISR et partitions sous-répliquées ;
- espace disque et débit réseau ;
- lag par consumer group ;
- alertes DLQ, échecs de traitement et indisponibilité du broker.

La réplication Kafka protège contre la panne d'un broker ; elle ne remplace ni les sauvegardes PostgreSQL, ni une stratégie de restauration après suppression ou corruption logique. La politique de rétention des topics et le replay contrôlé des événements seront documentés séparément.

## 7. Applications et exposition réseau

- Frontend : Deployment à deux replicas derrière l'Ingress HTTPS.
- FastAPI : Deployment à deux replicas au minimum ; même image API GHCR que les workers, avec une commande différente.
- Relais Outbox et consumer audit : Deployments indépendants, chacun avec son propre nombre de replicas et sa stratégie de déploiement.
- Keycloak : mode production, PostgreSQL persistant et deux replicas minimum ; abandon de la base H2 et du mode `start-dev` du Compose actuel.
- Prometheus/Grafana : accès privé, rétention et volumes définis ; métriques Kubernetes, CNPG et Strimzi.
- Readiness, startup et liveness probes, ressources CPU/RAM, PodDisruptionBudgets et topology spread constraints sur les services répliqués.

Les services doivent être répartis sur les nœuds et domaines de panne. Les PDB limitent les interruptions volontaires, mais ne protègent pas contre une panne brutale d'un nœud ; les replicas et leur répartition restent indispensables.

## 8. Sauvegarde du cluster K3s et secrets

- Activer les snapshots etcd planifiés.
- Copier les snapshots vers un stockage objet externe au cluster.
- Conserver les secrets de sauvegarde hors du cluster et limiter leurs droits d'écriture.
- Sauvegarder séparément le token serveur K3s `/var/lib/rancher/k3s/server/token` dans un coffre sécurisé.
- Tester la restauration dans une procédure documentée, y compris vers des hôtes de remplacement.

Le token serveur est nécessaire à la restauration car il protège les données confidentielles du datastore. Un snapshot etcd seul ne suffit donc pas. Les snapshots doivent être chiffrés et leur accès strictement contrôlé.

Velero pourra être évalué pour les ressources Kubernetes et les snapshots de volumes si la StorageClass le permet ; il ne remplace pas les sauvegardes natives PostgreSQL et les WAL.

## 9. CI/CD et organisation du dépôt

La publication GHCR est déjà opérationnelle. La prochaine évolution ne doit pas créer une deuxième chaîne de build pour Kafka ou les workers.

Organisation proposée :
- `deploy/k3s/base/` : namespaces, quotas, politiques réseau communes et ressources de base ;
- `deploy/k3s/overlays/lab/` : paramètres du laboratoire ;
- `deploy/k3s/overlays/ha/` : paramètres de la cible HA ;
- ressources Strimzi et CloudNativePG versionnées séparément des ressources applicatives.

### Sécurité du contexte d'administration

Tous les scripts d'installation des opérateurs, de préflight et d'application des couches Kafka/CNPG exigent désormais `PME_KUBE_CONTEXT`. Chaque appel à l'API Kubernetes est exécuté avec `kubectl --context "$PME_KUBE_CONTEXT"` ; aucun script ne s'appuie sur le contexte actif par défaut et aucun ne lance `kubectl config use-context`. La CI contrôle cette règle afin d'éviter une application accidentelle sur un cluster différent de la cible HA approuvée.

Règles de livraison :
1. valider les manifests (YAML, Kustomize, schémas Kubernetes et scans IaC) dans la CI ;
2. construire les images seulement après CI et Security ;
3. référencer les images par digest OCI GHCR, pas par `latest` ni par tag mobile `develop` ;
4. exécuter les migrations Alembic comme Job contrôlé avant le rollout ;
5. prévoir une approbation manuelle pour la promotion vers l'environnement hébergé ;
6. documenter le rollback applicatif et la compatibilité des migrations.

La CD GHCR actuelle ne déploie rien sur un cluster. Aucun workflow de déploiement ne sera activé tant que l'environnement, les secrets et la stratégie de rollback ne seront pas définis.

## 10. Stratégie de réalisation sans gaspiller les ressources

### Étape A — décisions bloquantes

À valider avant de créer des ressources :
- fournisseur, région et domaines de disponibilité ;
- nombre de machines, type CPU/RAM et budget plafond ;
- stockage bloc/CSI, performances et sauvegardes ;
- stockage objet S3-compatible et politique de rétention ;
- adresse API K3s, DNS et ingress HTTPS ;
- objectifs RPO/RTO et durée maximale de reprise ;
- exposition et accès à l'environnement de démonstration.

### Étape B — travail dépôt sans infrastructure payante

- ajouter la structure Kustomize ;
- épingler les versions et digests des opérateurs et images après vérification ;
- définir les namespaces, RBAC, NetworkPolicies, quotas et Pod Security ;
- valider les manifests et chart/operator resources en CI ;
- écrire les procédures de sauvegarde et de restauration.

### Étape C — laboratoire isolé

Exécuter les manifests dans le cluster unique `pme-demo` du Codespace lorsqu'il dispose des ressources et du stockage requis. Le laboratoire contient déjà trois serveurs K3s/etcd et trois agents ; il peut valider les CRD, les opérateurs et les déploiements. Les zones de topologie restent simulées et les six nœuds partagent le même hôte : cela ne prouve pas la tolérance à la perte d'un hôte physique. Le profil applicatif courant conserve ses StatefulSets PostgreSQL et Kafka de démonstration ; ne pas le confondre avec les clusters CNPG/Strimzi à trois instances décrits dans les sections suivantes.

### Étape D — validation HA réelle

Sur trois domaines de panne indépendants :
- perte d'un serveur K3s ;
- perte d'un nœud de travail ;
- bascule PostgreSQL ;
- perte d'un broker et d'un contrôleur Kafka ;
- redémarrage du consommateur avec reprise et DLQ ;
- restauration PostgreSQL par PITR ;
- restauration etcd avec le token sauvegardé.

## 11. Décisions restant ouvertes

| Sujet | Proposition | Validation requise |
|---|---|---|
| Version Kubernetes | K3s 1.36.7 | Compatibilité finale opérateurs/hébergeur |
| Kafka | Strimzi 1.3.1 + Kafka 4.3.2 | Alignement du broker Compose et digest |
| PostgreSQL | CNPG 1.30.2 + PostgreSQL 18.7 | Image OCI exacte et tests de charge |
| Backups PostgreSQL | Barman Cloud Plugin 0.16.0 | Fournisseur S3, chiffrement et rétention |
| Stockage PVC | CSI bloc hébergeur ou Longhorn | Choix selon région, budget et performance |
| Réplication PostgreSQL | 3 instances | Asynchrone ou synchrone selon RPO |
| Ingress | HTTPS avec contrôleur maintenu | DNS, fournisseur et terminaison TLS |
| RPO / RTO | À définir | Accord projet et démonstration mesurée |
| Budget | À chiffrer | Validation avant provisionnement |

## 12. Références officielles vérifiées

- [K3s — exigences matérielles](https://docs.k3s.io/installation/requirements)
- [K3s — HA avec etcd embarqué](https://docs.k3s.io/installation/ha-embedded)
- [K3s — sauvegarde et restauration](https://docs.k3s.io/datastore/backup-restore)
- [K3s — snapshots etcd](https://docs.k3s.io/cli/etcd-snapshot)
- [Strimzi — versions et publication](https://github.com/strimzi/strimzi-kafka-operator/releases)
- [Strimzi 1.3.1 — documentation de déploiement](https://strimzi.io/docs/operators/1.3.1/deploying)
- [Strimzi 1.3.1 — référence API](https://strimzi.io/docs/operators/1.3.1/configuring)
- [Strimzi — déploiement KRaft et node pools](https://strimzi.io/docs/operators/latest/full/deploying)
- [CloudNativePG — versions supportées](https://cloudnative-pg.io/docs/devel/supported_releases/)
- [CloudNativePG — releases](https://github.com/cloudnative-pg/cloudnative-pg/releases)
- [CloudNativePG — sauvegardes](https://cloudnative-pg.io/documentation/current/backup/)
- [Barman Cloud Plugin — releases](https://github.com/cloudnative-pg/plugin-barman-cloud/releases)
- [Kubernetes — PersistentVolumes locaux et contraintes de nœud](https://kubernetes.io/docs/concepts/storage/volumes/)
- [Kubernetes — PodDisruptionBudgets](https://kubernetes.io/docs/concepts/workloads/pods/disruptions/)


## État d'implémentation applicative au 5 décembre 2026

La couche K3s applicative a maintenant ses premiers manifests dans deploy/k3s/app-runtime :

- deux replicas du relais Outbox et deux replicas du consommateur d'audit ;
- secrets Kafka séparés par identité technique et montés en lecture seule ;
- secret applicatif PostgreSQL synchronisé de pme-data vers pme-app sans afficher sa valeur ;
- limites CPU/mémoire, PodDisruptionBudgets, répartition stricte entre deux zones et egress restreint ;
- image API de build publiée et référencée par tag SHA et digest OCI immuable.

La recette d'installation est décrite dans docs/34-k3s-workers-applicatifs.md. La CI valide les manifests et les scripts, mais **aucun Pod de cette couche n'a été déployé sur un cluster K3s hébergé**. Les connexions Kafka/PG, refus ACL, tests de reprise et bascules restent à exécuter sur la cible réelle.

L'API, le frontend, Keycloak de production et l'Ingress restent des lots distincts. Les probes des deux workers Kafka sont intégrées à la couche `app-runtime` et utilisent l'image API publiée par la CD sur le commit `c26f973fe96d584f9ec87682a6a2c77d053ed122`. Le port de métriques du consommateur n'est pas assimilé à une sonde de disponibilité Kafka.


## Endpoint de santé des workers — évolution du 5 décembre 2026

Le code applicatif des workers expose désormais /health/live et /health/ready sur le port 9108, séparément des métriques Prometheus. La readiness du relais vérifie Kafka et PostgreSQL ; celle du consommateur vérifie l'affectation du consumer group, PostgreSQL et les topics retry/DLQ.

La CD GHCR a publié le 5 décembre 2026 l'image API multi-architecture (linux/amd64 et linux/arm64) construite depuis le commit fusionné `c26f973fe96d584f9ec87682a6a2c77d053ed122` :
- tag de traçabilité : `sha-c26f973fe96d584f9ec87682a6a2c77d053ed122` ;
- digest OCI : `sha256:dacef1c8cd368cc3d606394c16f9795e135de395c46e18fc0435f538799a1371` ;
- provenance de build attestée par GitHub Actions.

Les deux Deployments `outbox-relay` et `order-audit-consumer` référencent ce digest immuable et configurent les probes Kubernetes :
- `startupProbe` : `GET /health/live`, période 2 s, seuil 60 échecs ;
- `readinessProbe` : `GET /health/ready`, période 5 s, seuil 2 échecs ;
- `livenessProbe` : `GET /health/live`, période 20 s, seuil 3 échecs.

Le serveur HTTP des workers écoute sur le port Pod 9108. Le port Prometheus du consommateur reste 9109 et reste le seul port publié par son Service. La NetworkPolicy egress ne sélectionne que les Pods nommés `outbox-relay` et `order-audit-consumer`, afin de ne pas restreindre de futurs workloads API ou Keycloak. La CI valide la configuration et le digest ; **aucun worker n'a encore été appliqué à un cluster K3s hébergé**.
