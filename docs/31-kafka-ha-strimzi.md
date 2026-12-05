# Kafka hautement disponible avec Strimzi et KRaft

Date : 5 décembre 2026  
Statut : manifests déclaratifs et contrôles CI proposés ; aucun cluster Kafka hébergé n'a été déployé  
Issues : [#93 — déploiement K3s HA](https://github.com/ramsses-tining/petite-maison-epouvante/issues/93), [#102 — architecture cible](https://github.com/ramsses-tining/petite-maison-epouvante/issues/102), [#104 — flux métier Kafka](https://github.com/ramsses-tining/petite-maison-epouvante/issues/104)

## 1. Objectif et limites

Cette tranche prépare l'exploitation de Kafka sur K3s avec Strimzi. Elle complète le broker Compose de développement ; elle ne le remplace pas et ne le transforme pas en cluster HA.

| Élément | Développement Compose | Cible K3s |
|---|---|---|
| Gestion | Conteneur Kafka Native PME | Strimzi Operator |
| Mode | KRaft mono-nœud | KRaft, rôles séparés |
| Nœuds | 1 broker/controller combiné | 3 contrôleurs + 3 brokers |
| Réplication topics | RF=1 | RF=3, min ISR=2 |
| Transport | PLAINTEXT, loopback | listener interne TLS + SCRAM-SHA-512 |
| Stockage | Éphémère | PVC CSI pme-ha-block |
| Administration topics | script Python au démarrage | ressources KafkaTopic |
| Comptes | aucun mécanisme d'auth local | KafkaUser, ACL ciblées |
| Supervision | métriques du consommateur PME | JMX Prometheus + Kafka Exporter + Grafana |

**Ce que la PR prépare :** manifests Kustomize, procédure d'installation vérifiée, préflight sans mutation, script d'application explicite, topics et ACL, règles de métriques et validations CI.

**Ce qu'elle ne fait pas :** provisionner K3s, installer un CSI, créer des volumes chez un fournisseur, déployer un broker, exposer un listener public, connecter les workers Python au listener SCRAM, déployer Prometheus sur K3s ou prouver un failover physique. L'application des manifests sur un cluster crée des ressources et des demandes de PVC ; elle doit être exécutée uniquement après validation de la cible d'hébergement et du budget.

## 2. Versions et provenance

| Composant | Version | Verrouillage |
|---|---:|---|
| Kubernetes cible | 1.36.x (K3s) | même matrice que le lot CNPG 1.30.2 |
| Strimzi Cluster Operator | 1.3.1 | manifests de release vérifiés par SHA-256 |
| Apache Kafka | 4.3.2 | image OCI par digest SHA-256 |
| CRD Kafka / NodePool / Topic / User | Strimzi 1.3.1 | release CRDs vérifiée par SHA-256 |
| Kafka Exporter / sidecars Strimzi | release 1.3.1 | références d'images réécrites en digest dans l'installateur |

Strimzi 1.3.1 prend en charge les versions Kubernetes 1.32 à 1.37 et les versions Kafka jusqu'à 4.3.2 dans sa matrice publiée. Le projet reste aligné sur Kubernetes 1.36.x pour éviter de multiplier les versions de plateforme avec le lot CloudNativePG.

L'installateur conserve les fichiers upstream non modifiés dans Git : il télécharge les artefacts de release 1.3.1, vérifie leurs SHA-256 attendus, remplace le namespace myproject du manifeste opérateur par pme-messaging, puis verrouille toutes les images Strimzi par digest avant kubectl apply. Si le téléchargement ou le checksum diffère, le script s'arrête. Les digests exacts et leurs tags restent dans scripts/install_k3s_kafka_operator.sh.

Le ConfigMap JMX est dérivé de l'exemple métriques livré avec la release Strimzi 1.3.1 (examples/metrics/kafka-metrics.yaml). Il inclut les règles KRaft, broker, topics et réseau ; il n'est pas un exporter artisanal de métriques.

## 3. Architecture

~~~mermaid
flowchart TB
    App["API / Outbox relay / audit consumer - namespace pme-app"] -->|"TLS + SCRAM - 9093"| Bootstrap["pme-kafka-kafka-bootstrap - listener interne"]
    Bootstrap --> B1["Broker 0 - zone A - PVC"]
    Bootstrap --> B2["Broker 1 - zone B - PVC"]
    Bootstrap --> B3["Broker 2 - zone C - PVC"]
    C1["Controller 0 - zone A - PVC"] --- B1
    C2["Controller 1 - zone B - PVC"] --- B2
    C3["Controller 2 - zone C - PVC"] --- B3
    Prom["Prometheus - namespace pme-observability"] -->|"JMX + Kafka Exporter"| B1
    Prom --> B2
    Prom --> B3
    Prom --> Grafana["Grafana - dashboard Kafka HA"]
~~~

Le cluster Kafka est défini par une ressource Kafka pme-kafka annotée strimzi.io/kraft: enabled et strimzi.io/node-pools: enabled. Deux ressources KafkaNodePool gèrent séparément les rôles :
- controllers : trois Pods exclusivement contrôleurs, quorum KRaft ;
- brokers : trois Pods exclusivement brokers, stockage des partitions.

Le plan de données broker et le quorum de métadonnées ne partagent donc pas les mêmes Pods. Trois contrôleurs maintiennent un quorum majoritaire et tolèrent la perte d'un contrôleur. Le facteur de réplication 3 et min.insync.replicas=2 permettent aux producteurs configurés avec acks=all de continuer avec deux réplicas synchronisés, si le cluster conserve un ISR suffisant.

Les Pods de chaque pool sont répartis sur trois valeurs de topology.kubernetes.io/zone avec maxSkew: 1, minDomains: 3 et DoNotSchedule. Le rack awareness Strimzi expose également l'étiquette de zone à Kafka pour placer les replicas dans des domaines de panne distincts. Trois zones Kubernetes ne sont une preuve de résilience physique que si l'hébergeur garantit leur indépendance réelle.

## 4. Stockage et dimensionnement

Chaque contrôleur reçoit un PVC initial de 10 Gi ; chaque broker reçoit un PVC initial de 100 Gi. Ces chiffres sont des valeurs de départ pour le prototype et devront être recalibrés avec la taille des événements, le débit, la rétention, les IOPS et le temps de rattrapage des replicas. Ils ne constituent pas une estimation fournisseur.

Les six volumes utilisent la StorageClass pme-ha-block déjà définie comme contrat d'intégration dans la documentation PostgreSQL :
- provisionneur CSI bloc du fournisseur, pas rancher.io/local-path ;
- WaitForFirstConsumer pour prendre en compte la zone du Pod ;
- extension des PVC autorisée ;
- `reclaimPolicy: Retain` pour éviter la suppression automatique du volume si un PVC est libéré ;
- performances, réplication et comportement après perte d'une zone documentés par le fournisseur.

Les claims sont protégés par deleteClaim: false afin qu'un retrait accidentel du KafkaNodePool ne supprime pas automatiquement les données. Cela n'est pas une sauvegarde et ne protège pas contre la suppression manuelle d'un PVC/PV. Une reprise complète après corruption/suppression logique et la stratégie d'export des événements restent à définir séparément.

Le script `preflight_k3s_storage.sh`, appelé par `preflight_k3s_kafka_ha.sh`, est sans mutation : il vérifie Kubernetes 1.36.x, le contrôle etcd de l'API, trois serveurs control-plane Ready dans trois zones, au moins trois workers Ready/planifiables couvrant ces zones, et la StorageClass `pme-ha-block` (`WaitForFirstConsumer`, `Retain`, expansion activée). Il ne crée ni StorageClass ni nœud.

## 5. Topics, livraison et contrats

Trois KafkaTopic versionnés reflètent le flux déjà livré dans l'application :
- orders.created.v1 : événement initial order.created ;
- orders.created.retry.v1 : reprises du consommateur ;
- orders.created.dlq.v1 : messages invalides ou épuisant les cinq tentatives.

Ils utilisent trois partitions, RF=3 et min.insync.replicas=2. Les topics métier et retry conservent sept jours ; la DLQ conserve trente jours comme valeur initiale à confirmer avec la procédure d'exploitation et les règles de données. Le nombre de partitions ne doit pas être augmenté à la légère : cela peut modifier l'affectation des clés et l'ordre observé lors de la consommation.

Le relais outbox utilise déjà aggregate_id (ID de commande) comme clé Kafka afin de conserver l'ordre d'un agrégat dans sa partition. Le producer existant demande acks=all et active l'idempotence du producteur. La livraison reste au moins une fois entre PostgreSQL et Kafka : un arrêt après ACK Kafka et avant le commit PostgreSQL peut rediffuser le même event_id. Le consommateur garde donc sa déduplication persistante par event_id ; aucun exactly-once global n'est promis.

Kafka ne devient pas la source de vérité des commandes ou du stock. PostgreSQL conserve les transactions métier et l'Outbox ; Kafka transporte les événements vers des consommateurs indépendants.

## 6. Sécurité du transport et des comptes

Le seul listener client défini est internal sur le port TCP 9093, type internal, TLS activé et authentification SCRAM-SHA-512. Aucun NodePort, LoadBalancer, Route, Ingress ou listener externe n'est créé. Les Services bootstrap et broker restent internes au cluster.

L'autorisation simple utilise les ACL Strimzi :
- pme-outbox-relay : Write/Describe sur orders.created.v1 et IdempotentWrite au niveau cluster pour le producteur idempotent ;
- pme-order-audit-consumer : Read/Describe sur le topic principal, Read/Write/Describe sur le topic retry, Write/Describe sur la DLQ, Read/Describe sur le consumer group pme-order-audit-v1 et IdempotentWrite au niveau cluster pour ses publications retry/DLQ.

Les KafkaUser provoquent la création des Secrets de mot de passe SCRAM par le User Operator. Aucun Secret ni mot de passe n'est stocké dans Git. Ils sont créés dans pme-messaging. Pour des Pods clients dans un namespace distinct, les identifiants doivent être distribués par un mécanisme de secrets approuvé (par exemple External Secrets) ; les Secrets Kubernetes ne sont pas partageables directement entre namespaces.

La NetworkPolicy autorise l'intercommunication Strimzi/Kafka dans pme-messaging, les clients uniquement depuis pme-app vers 9093, et Prometheus depuis pme-observability vers 9404. Elle ne modifie pas les règles egress ; une politique egress stricte nécessitera d'autoriser explicitement DNS, API Kubernetes et les flux de contrôle requis, après validation CNI.

### Intégration des clients Python

Les fabriques partagées des workers prennent désormais en charge SASL_SSL + SCRAM-SHA-512 avec kafka-python 3.0.13. Le relais Outbox, le consommateur d'audit et le smoke test utilisent cette configuration. Le mot de passe est lu depuis un fichier Secret monté en lecture seule ; la CA est chargée depuis un fichier PEM et la vérification du nom du broker reste activée. Le profil Compose et le laboratoire pme-demo restent PLAINTEXT par défaut.

Le manifeste deploy/k3s/kafka-clients prépare le namespace pme-app et une ConfigMap sans identifiants. Le script scripts/sync_k3s_kafka_client_secrets.sh copie la CA et les deux clés password Strimzi depuis pme-messaging vers trois Secrets séparés dans pme-app. La procédure et les snippets de montage en lecture seule sont dans [docs/32-kafka-clients-tls-scram.md](32-kafka-clients-tls-scram.md).

**Limite restante :** aucun Deployment API/worker K3s n'est encore défini dans deploy/k3s, et aucune connexion à un cluster Strimzi hébergé n'a été exécutée. Les clients sont prêts au niveau du code et des contrats de secrets, mais les Pods applicatifs, les tests de mauvais mot de passe, les connexions refusées, les ACL sur le broker réel et les scénarios de reprise live restent à réaliser. Le profil Compose local reste inchangé.

## 7. Observabilité et Grafana

La configuration JMX Prometheus utilise l'exemple officiel Strimzi 1.3.1 et inclut les compteurs KRaft, broker et topics. Le validateur statique contrôle l'UID, le nombre de panneaux et les principales métriques du dashboard ; le job d'intégration interroge ensuite l'API Grafana pour confirmer que le dashboard est effectivement provisionné. Kafka Exporter ne surveille que les trois topics de PME et le consumer group pme-order-audit-v1, afin d'éviter de publier des métriques d'autres workloads.

Le dashboard infra/observability/grafana/dashboards/pme-kafka-strimzi-ha.json fournit les panneaux de disponibilité des brokers/contrôleurs, leader/partition, partitions sous-répliquées, lag de groupe et débit. Il est provisionné avec les autres dashboards Grafana du dépôt.

La configuration Prometheus locale de Compose ne peut pas découvrir des Pods K3s depuis le réseau Docker. prometheus-scrape-example.yaml fournit un exemple de découverte Kubernetes par annotations ; il requiert un ServiceAccount/RBAC get/list/watch sur Pods et Namespaces et doit être intégré au Prometheus effectivement déployé dans K3s. Tant que ce scrape n'est pas activé, le dashboard hébergé peut afficher No data : cela ne signifie pas que les métriques sont en panne. Les métriques outbox du consommateur existant et les métriques des brokers sont deux plans de supervision distincts.

## 8. Installation et application

### Contexte Kubernetes obligatoire

Liste les contextes présents dans le kubeconfig, puis sélectionne explicitement le contexte HA que tu as vérifié :

```bash
kubectl config get-contexts
export PME_KUBE_CONTEXT="<nom-exact-du-contexte-k3s-ha-approuve>"
```

Les scripts d'installation, de préflight et d'application refusent de démarrer sans ce contexte. Chaque commande distante utilise `kubectl --context "$PME_KUBE_CONTEXT"` ; le contexte actif de ton poste n'est jamais modifié.

### Étape 1 — vérifier les prérequis

Sur une machine disposant de kubectl, curl, sha256sum, sed, grep et Python 3, avec un kubeconfig vers la cible approuvée :

~~~
PME_KUBE_CONTEXT="$PME_KUBE_CONTEXT" bash scripts/preflight_k3s_kafka_ha.sh
~~~

Le résultat attendu doit annoncer Kubernetes 1.36.x, le contrôle etcd OK, trois serveurs control-plane et trois workers répartis sur trois zones, ainsi que la StorageClass CSI `pme-ha-block` en `WaitForFirstConsumer`/`Retain`. Le script n'applique aucune ressource.

### Étape 2 — installer l'opérateur Strimzi

~~~
PME_KUBE_CONTEXT="$PME_KUBE_CONTEXT" bash scripts/install_k3s_kafka_operator.sh
kubectl --context "$PME_KUBE_CONTEXT" get pods -n pme-messaging
kubectl --context "$PME_KUBE_CONTEXT" get crd kafkas.kafka.strimzi.io kafkanodepools.kafka.strimzi.io kafkatopics.kafka.strimzi.io kafkausers.kafka.strimzi.io
~~~

Le script relance d'abord le préflight K3s HA et CSI, vérifie les empreintes des CRD et du manifeste officiel de l'opérateur, puis verrouille les références d'images. Il installe uniquement les CRD et le Cluster Operator.

### Étape 3 — appliquer le cluster métier

Après validation du fournisseur, des ressources et du coût des six volumes :

~~~
PME_KUBE_CONTEXT="$PME_KUBE_CONTEXT" bash scripts/apply_k3s_kafka_ha.sh
~~~

Ce script relance le préflight, attend l'opérateur et les CRD, applique Kustomize puis attend la condition Ready du Kafka cluster. En cas d'échec, il affiche les Pools, Pods, PVC et la description de la ressource Kafka.

### Étape 4 — vérifier les états

~~~
kubectl --context "$PME_KUBE_CONTEXT" get kafka,kafkanodepool,kafkatopic,kafkauser -n pme-messaging
kubectl --context "$PME_KUBE_CONTEXT" get pods,pvc -n pme-messaging -o wide
kubectl --context "$PME_KUBE_CONTEXT" get networkpolicy -n pme-messaging
kubectl --context "$PME_KUBE_CONTEXT" describe kafka pme-kafka -n pme-messaging
~~~

Les résultats attendus sont un cluster Ready, trois contrôleurs, trois brokers, trois topics avec trois replicas chacun, deux comptes SCRAM, six PVC liés et une NetworkPolicy active. Ces résultats ne peuvent être constatés qu'après une application réelle sur la cible.

### Étape 5 — préparer la configuration et les Secrets des clients

Une fois les KafkaUser Ready, consulter docs/32-kafka-clients-tls-scram.md, puis exécuter :

~~~
python3 scripts/check_k3s_kafka_clients.py
PME_KUBE_CONTEXT="$PME_KUBE_CONTEXT" bash scripts/sync_k3s_kafka_client_secrets.sh
~~~

Cette étape crée seulement le namespace applicatif, la ConfigMap non sensible et les trois Secrets nécessaires au montage par les futurs Pods. Elle ne déploie pas les workers ni l'API.

## 9. Scénarios de validation HA après déploiement

À réaliser sur trois domaines de panne réellement indépendants, dans une fenêtre de test autorisée :

1. Vérifier l'élection du contrôleur actif et l'état du quorum KRaft.
2. Produire des événements de commande de test et confirmer la présence de toutes les répliques ISR sur chaque topic.
3. Arrêter un broker de laboratoire de façon contrôlée ; vérifier que le topic critique reste disponible avec deux réplicas synchronisés et que le producer acks=all continue lorsque min ISR=2 est satisfait.
4. Redémarrer le broker ; vérifier la réintégration de ses réplicas et le retour à zéro des partitions sous-répliquées.
5. Arrêter un contrôleur ; confirmer que les deux contrôleurs restants maintiennent le quorum, puis restaurer le troisième.
6. Redémarrer le consumer ; confirmer le rattrapage du lag et l'absence de double effet métier grâce à event_id.
7. Tester l'authentification sans mot de passe, avec mot de passe incorrect, puis les accès non autorisés aux topics ; les connexions doivent être refusées.
8. Vérifier une DLQ, conserver le message, faire un replay contrôlé et confirmer que l'audit reste idempotent.
9. Contrôler les panels Grafana, les alertes et les événements de la fenêtre de panne.

Ne pas tester la suppression d'un PVC ou la perte d'une zone sur un environnement partagé sans procédure de restauration et accord explicite. Une CI verte sur le rendu YAML ne remplace pas ces exercices.

## 10. Mise à niveau, rollback et protection des données

Strimzi gère les changements de versions via le Cluster Operator. Une mise à jour Kafka est une opération contrôlée : vérifier les chemins de mise à niveau pris en charge dans la documentation de la version cible, lire les notes de version, faire une sauvegarde/export des événements utiles, valider la compatibilité des clients, puis procéder progressivement. Ne jamais modifier simultanément le digest de l'opérateur, la version Kafka et la configuration de stockage dans une même opération de maintenance.

Le rollback d'un opérateur n'est pas une garantie de rollback des formats de données Kafka. Ne pas revenir aveuglément à un ancien binaire après une mise à niveau de format de journal ou de metadata. La procédure de reprise doit privilégier la restauration compatible de cluster ou la reconstruction/relecture contrôlée depuis la source métier PostgreSQL/Outbox.

Les PVC restent deleteClaim=false, mais un snapshot CSI ou une sauvegarde Kafka externe n'est pas encore configuré. La réplication intra-cluster n'est pas un backup. Définir la politique d'export, la rétention et le PRA Kafka avant production.

## 11. Contrôles automatisés fournis

| Contrôle | Portée | Limite |
|---|---|---|
| check_k3s_kafka_ha.py | versions déclarées, pools, PVC, RF/min ISR, TLS/SCRAM, ACL, NetworkPolicy, absence de Secrets | validation statique des YAML |
| validate_kustomize.sh | rendu Kustomize, kubeconform avec CRD tierces ignorées, image pins, scripts | ne valide pas la réconciliation Strimzi sur cluster |
| workflow CI | shell syntax + contrôles PyYAML/Kustomize | pas de test live K3s dans cette tranche |
| préflight HA commun | version API, état etcd, 3 control-plane, 3 workers/3 zones, StorageClass WaitForFirstConsumer/Retain | lecture seule, dépend du contexte et des labels déclarés |
| script apply | préflight, état opérateur, apply Kustomize et attente Ready | crée réellement les ressources lorsqu'exécuté |
| check_k3s_kafka_clients.py | ConfigMap, bootstrap TLS/SCRAM, chemins de fichiers, absence de Secret versionné | validation statique du contrat client |
| sync_k3s_kafka_client_secrets.sh | copie CA et mots de passe Strimzi via fichiers temporaires privés | n'installe pas les Deployments applicatifs et doit être exécuté avec une RBAC ciblée |

La CI doit rester indépendante d'un cluster ou d'identifiants cloud. Aucun Secret, mot de passe, bucket ou endpoint fournisseur n'est commité.

## 12. Références officielles

- [Strimzi 1.3.1 — release et artefacts](https://github.com/strimzi/strimzi-kafka-operator/releases/tag/1.3.1)
- [Strimzi 1.3.1 — installation et KRaft](https://strimzi.io/docs/operators/1.3.1/deploying)
- [Strimzi 1.3.1 — configuration, KafkaUser et ACL](https://strimzi.io/docs/operators/1.3.1/configuring)
- [Exemple officiel des métriques Strimzi 1.3.1](https://github.com/strimzi/strimzi-kafka-operator/blob/1.3.1/examples/metrics/kafka-metrics.yaml)
- [Kubernetes — NetworkPolicies](https://kubernetes.io/docs/concepts/services-networking/network-policies/)
- [Kubernetes — StorageClasses](https://kubernetes.io/docs/concepts/storage/storage-classes/)


## 13. Vérification du CSI et des six volumes Kafka

L'installation de Strimzi et l'application du cluster Kafka sont désormais bloquées si le CSI n'est pas enregistré sur les trois workers HA. Le préflight est en lecture seule. Après déploiement conjoint de PostgreSQL et Kafka, lancer **scripts/verify_k3s_storage_runtime.sh** : il contrôle les six PVC Kafka et les trois PVC PostgreSQL déjà provisionnés, leur état Bound, leur PV CSI, la référence du claim et **persistentVolumeReclaimPolicy: Retain**.

Le contrôle ne prouve pas à lui seul la réplication physique du stockage ni la tolérance à la perte d'une zone. La topologie, les capacités et les tests du fournisseur sont détaillés dans [docs/35-stockage-csi-ha-et-recette.md](35-stockage-csi-ha-et-recette.md).
