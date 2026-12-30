# Kafka local et relais Outbox

## Architecture

L'API ne publie pas directement vers Kafka dans la requête HTTP. La transaction de commande enregistre orders, order_items, la réservation de stock et l'événement order.created dans outbox_events. Le worker indépendant publie ensuite cet événement dans le topic orders.created.v1.

~~~mermaid
flowchart LR
    API["FastAPI"] -->|"transaction unique"| DB[("PostgreSQL<br/>commandes + outbox")]
    DB -->|"événements non publiés"| Relay["Worker Outbox"]
    Relay -->|"key = aggregate_id"| Kafka[("Kafka KRaft<br/>orders.created.v1")]
    Kafka -->|"ACK"| Relay
    Relay -->|"published_at"| DB
    Kafka -->|"au moins une fois"| Consumer["Consumer audit"]
    Consumer -->|"event_id unique"| Audit[("order_event_audit")]
    Consumer -->|"retry / DLQ"| Kafka
~~~

Le relais Outbox et le consommateur d'audit partagent la même image API PME ; seules leurs commandes de démarrage diffèrent. Le broker local utilise une image PME dérivée de l'image officielle Apache Kafka Native 4.4.0, épinglée par digest dans `infra/kafka/Dockerfile`. La couche locale met à jour BusyBox et OpenSSL avec des révisions fixes. Pour musl et musl-utils, elle exige une révision strictement supérieure à `1.2.6-r2` (la révision corrigée minimale est `1.2.6-r3`) tout en acceptant les révisions de maintenance ultérieures du dépôt Alpine v3.24 ; cela évite qu'un nouveau suffixe de révision publié par Alpine casse la construction. Apache réserve l'image native au développement et aux tests ; cela correspond à notre profil Compose, tandis que la cible hébergée restera Strimzi sur K3s. Cette image Kafka locale n'est pas publiée dans GHCR. La CD GHCR continue de publier les cinq images PME existantes, sans créer de package broker distinct.

## Contrat de message

Chaque message contient :

- event_id : UUID de la ligne Outbox, utilisé comme clé de déduplication par le consommateur d'audit ;
- event_type : order.created ;
- schema_version : entier 1 ;
- aggregate_type et aggregate_id ;
- occurred_at ;
- payload : données minimales déjà présentes dans l'Outbox, sans sujet OIDC, jeton ou adresse personnelle.

La clé Kafka est l'UUID de commande. Les messages relatifs au même agrégat sont routés vers la même partition. Le topic local possède trois partitions ; pour le broker local mono-nœud, son facteur de réplication est 1 et sa rétention est sept jours.

## Publication et reprise

Le producteur utilise kafka-python 3.0.13, acks=all et l'idempotence du producteur. Le worker attend l'accusé de livraison avant de mettre published_at à jour. En cas d'échec, il renseigne attempts, last_error et next_attempt_at avec un backoff exponentiel borné ; les autres agrégats peuvent continuer à être traités sans bloquer toute l'Outbox.

Le consommateur `order-audit-consumer` lit `orders.created.v1` et `orders.created.retry.v1` avec un consumer group dédié. Il écrit l'événement dans `order_event_audit`, dont `event_id` est la clé primaire. Il commit l'offset seulement après l'écriture durable, ou après l'accusé Kafka de publication vers la reprise ou la DLQ. Les messages invalides et les erreurs permanentes partent dans `orders.created.dlq.v1`. Le nombre de reprises est borné à cinq ; l'attente de retry est bornée à 60 secondes.

Le relais Outbox assure une livraison au moins une fois : si Kafka acquitte un message puis que le relais tombe avant le commit PostgreSQL, le même événement peut être publié à nouveau après reprise. Le consommateur d'audit absorbe ce doublon grâce à la clé primaire event_id et à son commit manuel d'offset après écriture durable. Cette protection rend la projection d'audit idempotente ; elle ne fournit pas un exactly-once global entre PostgreSQL et Kafka.

## Profils Compose

- Compose normal : API, frontend, PostgreSQL, Keycloak ; le broker Kafka et ses deux workers restent absents.
- Profil kafka : broker KRaft, initialisation des trois topics, worker Outbox et consommateur d'audit.

~~~bash
docker compose --profile kafka up --build --detach kafka outbox-relay order-audit-consumer
docker compose logs -f kafka outbox-relay order-audit-consumer
docker compose --profile kafka stop outbox-relay order-audit-consumer kafka-init kafka
~~~

Le port hôte 9092 est limité à 127.0.0.1. Les autres conteneurs utilisent kafka:19092. Les métriques du consommateur sont disponibles sur `http://127.0.0.1:9109/metrics` et sont scrappées par Prometheus sous le job `kafka-order-audit-consumer`. Lorsque le profil `kafka` n'est pas activé, la cible optionnelle apparaît sans données dans le panneau d'état ; elle est volontairement exclue de l'alerte générique de cible indisponible. Les alertes Kafka sur la DLQ, le lag et les retries s'évaluent lorsque le consommateur est actif. Les données du broker local sont éphémères et sont perdues lorsque le conteneur est recréé. L'image Kafka Native ne fournit pas les scripts shell de l'image JVM : l'initialisation du topic passe donc par KafkaAdminClient dans l'image API déjà publiée. Le protocole local est PLAINTEXT ; le profil n'est pas conçu pour être exposé sur un réseau public.

### Cible hébergée K3s / Strimzi

La topologie de référence n'est pas le broker Compose ci-dessus. La première proposition de manifests est décrite dans [docs/31-kafka-ha-strimzi.md](31-kafka-ha-strimzi.md) : Strimzi 1.3.1, Kafka 4.3.2 en KRaft, trois contrôleurs dédiés et trois brokers, chacun avec PVC, rack awareness par zone, TLS/SCRAM-SHA-512 et ACL minimales. Les topics métier sont déclarés dans Kubernetes avec RF=3 et min ISR=2 ; ils ne sont donc pas initialisés par le script Compose qui garde RF=1 sur son broker unique.

Les utilisateurs Kubernetes pme-outbox-relay et pme-order-audit-consumer sont créés par Strimzi. Leurs Secrets sont générés hors Git par le User Operator. **Les workers actuels ne consomment pas encore ces Secrets et ne configurent pas encore SASL/SCRAM/TLS** : le raccordement des paramètres kafka-python, le montage des Secrets dans les Deployments API/worker et les tests de bout en bout sur K3s constituent une tranche applicative distincte. Ne pas copier les mots de passe dans un fichier versionné ou dans une commande tracée par le shell.

Le protocole Compose local reste volontairement distinct : PLAINTEXT, éphémère, réplication 1 et accessible uniquement sur loopback. Il ne faut pas le présenter comme une configuration de production ni modifier son image Kafka Native 4.4.0 pour l'aligner sur Kafka 4.3.2 sans une PR séparée et des tests de compatibilité.

### Sécurité des clients hébergés K3s

Les fabriques Python partagées prennent désormais en charge les deux profils sans modifier Compose : PLAINTEXT reste le défaut local, tandis que le mode hébergé active explicitement SASL_SSL et SCRAM-SHA-512. Le consommateur, le relais Outbox et le smoke test utilisent la même configuration. En K3s, le username est fourni par le Deployment, la CA et le mot de passe sont montés depuis des fichiers Secret en lecture seule. La procédure de synchronisation entre pme-messaging et pme-app est détaillée dans [docs/32-kafka-clients-tls-scram.md](32-kafka-clients-tls-scram.md).

Aucun secret n'est inscrit dans Git, la ConfigMap ou une variable d'environnement contenant le mot de passe. Le raccordement du code et les contrats de montage sont préparés ; les Deployments applicatifs K3s de l'API et des workers, les tests de connexions acceptées/refusées sur le cluster hébergé et les validations ACL réelles restent à réaliser. Le script local kafka_topic_init reste réservé au profil Compose ; en K3s, les topics sont administrés par Strimzi KafkaTopic.

## CI, sécurité et CD

La CI crée un événement pendant que le profil Kafka est arrêté, démarre ensuite le broker et le relais, puis vérifie que l'événement est marqué publié dans PostgreSQL et réellement consommé. Elle vérifie aussi l'écriture d'audit, la rediffusion du même event_id, la route DLQ d'un message invalide, les métriques du consommateur dans Prometheus et les panneaux Grafana.

Security génère une SBOM CycloneDX et un rapport Trivy pour l'image Kafka locale durcie, en plus des scans existants. La base Apache reste épinglée par digest. BusyBox et OpenSSL conservent leurs révisions fixes ; musl et musl-utils doivent être strictement au-dessus de `1.2.6-r2`, ce qui impose au minimum la révision corrigée `1.2.6-r3` et accepte les révisions ultérieures du dépôt Alpine v3.24. La CD réutilise l'image API unique, qui contient FastAPI, le relais Outbox et le consommateur d'audit ; les deux workers sont lancés avec des commandes distinctes. Après fusion dans `develop`, cette image API est reconstruite et publiée dans GHCR après CI et Security sur le même SHA. La CD conserve les cinq packages applicatifs : aucun package worker ou broker Kafka supplémentaire n'est ajouté. Le broker de développement est construit localement à partir de cette base épinglée ; il n'ajoute pas de package GHCR à la CD. La publication GHCR conserve donc les cinq images applicatives et la seule image API partagée par l'API et le worker.

## Limites et prochaine étape

Ce profil de développement ne remplace pas Strimzi/K3s. Il inclut un consommateur d'audit idempotent, une table de déduplication et une DLQ pour le prototype local, mais pas de sécurité Kafka adaptée à un réseau hébergé. En K3s, la topologie multi-brokers Strimzi, le stockage, TLS/SCRAM, KafkaUser/ACL, NetworkPolicies et le dashboard brokers sont maintenant préparés. Le raccordement des clients Python aux fichiers Secret est également livré côté code et scripts ; les Deployments applicatifs K3s, tests d'authentification réels, supervision live du lag, sauvegarde/reprise Kafka et tests physiques de panne restent à effectuer. Les topics et le consumer group devront recevoir des ACL minimales ; le profil Compose local reste en PLAINTEXT et ne doit pas être exposé.

### Dépannage local

Le broker natif local écrit dans `/tmp/kraft-combined-logs` et ne conserve pas ses données à travers la recréation du conteneur. C'est volontaire pour éviter les problèmes de droits sur les volumes dans Compose ; en environnement K3s, la persistance sera portée par les PersistentVolumeClaims gérés par Strimzi. Pour diagnostiquer un échec du smoke test, consulter `docker compose --profile kafka logs kafka kafka-init outbox-relay order-audit-consumer`.
