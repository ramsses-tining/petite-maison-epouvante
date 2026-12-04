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

Le relais Outbox et le consommateur d'audit partagent la même image API PME ; seules leurs commandes de démarrage diffèrent. Le broker local utilise une image PME dérivée de l'image officielle Apache Kafka Native 4.4.0, épinglée par digest dans `infra/kafka/Dockerfile`. La couche locale met à jour BusyBox, OpenSSL et musl vers les révisions Alpine corrigées et figées. Apache réserve l'image native au développement et aux tests ; cela correspond à notre profil Compose, tandis que la cible hébergée restera Strimzi sur K3s. Cette image Kafka locale n'est pas publiée dans GHCR. La CD GHCR continue de publier les cinq images PME existantes, sans créer de package broker distinct.

## Contrat de message

Chaque message contient :

- event_id : UUID de la ligne Outbox, utilisé par le futur consommateur pour la déduplication ;
- event_type : order.created ;
- schema_version : entier 1 ;
- aggregate_type et aggregate_id ;
- occurred_at ;
- payload : données minimales déjà présentes dans l'Outbox, sans sujet OIDC, jeton ou adresse personnelle.

La clé Kafka est l'UUID de commande. Les messages relatifs au même agrégat sont routés vers la même partition. Le topic local possède trois partitions ; pour le broker local mono-nœud, son facteur de réplication est 1 et sa rétention est sept jours.

## Publication et reprise

Le producteur utilise kafka-python 3.0.13, acks=all et l'idempotence du producteur. Le worker attend l'accusé de livraison avant de mettre published_at à jour. En cas d'échec, il renseigne attempts, last_error et next_attempt_at avec un backoff exponentiel borné ; les autres agrégats peuvent continuer à être traités sans bloquer toute l'Outbox.

Le consommateur `order-audit-consumer` lit `orders.created.v1` et `orders.created.retry.v1` avec un consumer group dédié. Il écrit l'événement dans `order_event_audit`, dont `event_id` est la clé primaire. Il commit l'offset seulement après l'écriture durable, ou après l'accusé Kafka de publication vers la reprise ou la DLQ. Les messages invalides et les erreurs permanentes partent dans `orders.created.dlq.v1`. Le nombre de reprises est borné à cinq ; l'attente de retry est bornée à 60 secondes.

Cette livraison reste au moins une fois. Si Kafka acquitte un message puis que le worker tombe avant le commit PostgreSQL, le message sera publié à nouveau après reprise. L'idempotence du producteur couvre ses retries au cours d'une session, mais ne supprime pas cette fenêtre entre Kafka et PostgreSQL. Le consommateur idempotent avec contrainte unique sur event_id sera le lot suivant ; aucun exactly-once global n'est annoncé.

## Profils Compose

- Compose normal : API, frontend, PostgreSQL, Keycloak ; Kafka et worker restent absents.
- Profil kafka : broker KRaft, initialisation des trois topics, worker Outbox et consommateur d'audit.

~~~bash
docker compose --profile kafka up --build --detach kafka outbox-relay order-audit-consumer
docker compose logs -f kafka outbox-relay order-audit-consumer
docker compose --profile kafka stop outbox-relay order-audit-consumer kafka-init kafka
~~~

Le port hôte 9092 est limité à 127.0.0.1. Les autres conteneurs utilisent kafka:19092. Les métriques du consommateur sont disponibles sur `http://127.0.0.1:9109/metrics`. Les données du broker local sont éphémères et sont perdues lorsque le conteneur est recréé. L'image Kafka Native ne fournit pas les scripts shell de l'image JVM : l'initialisation du topic passe donc par KafkaAdminClient dans l'image API déjà publiée. Le protocole local est PLAINTEXT ; le profil n'est pas conçu pour être exposé sur un réseau public.

## CI, sécurité et CD

La CI crée un événement pendant que le profil Kafka est arrêté, démarre ensuite le broker et le relais, puis vérifie que l'événement est marqué publié dans PostgreSQL et qu'il est réellement consommable depuis le topic. La CI vérifie aussi la persistance d'audit, la rediffusion du même event_id, la route DLQ d'un message invalide et l'exposition des métriques du consommateur.

Security génère une SBOM CycloneDX et un rapport Trivy pour l'image Kafka locale durcie, en plus des scans existants. La base Apache reste épinglée par digest et les versions Alpine corrigées sont fixées dans le Dockerfile. La CD réutilise l'image API unique, qui contient l'API et le worker ; elle republie cette image dans GHCR après CI et Security sur le même SHA. Le broker de développement est construit localement à partir de cette base épinglée ; il n'ajoute pas de package GHCR à la CD. La publication GHCR conserve donc les cinq images applicatives et la seule image API partagée par l'API et le worker.

## Limites et prochaine étape

Ce profil de développement ne remplace pas Strimzi/K3s. Il n'inclut pas encore de consommateur métier, de table de déduplication, de DLQ ni d'authentification Kafka : ces éléments sont à traiter avant la cible hébergée. En K3s, prévoir plusieurs brokers, le facteur de réplication adapté, TLS, KafkaUser/ACL, NetworkPolicies, stockage et supervision du lag. Les topics et le consumer group devront recevoir des ACL minimales ; le profil Compose local reste en PLAINTEXT et ne doit pas être exposé.


### Dépannage local

Le broker natif local écrit dans `/tmp/kraft-combined-logs` et ne conserve pas ses données à travers la recréation du conteneur. C'est volontaire pour éviter les problèmes de droits sur les volumes dans Compose ; en environnement K3s, la persistance sera portée par les PersistentVolumeClaims gérés par Strimzi. Pour diagnostiquer un échec du smoke test, consulter `docker compose --profile kafka logs kafka kafka-init outbox-relay`.
