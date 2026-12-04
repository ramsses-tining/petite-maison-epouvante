# Kafka — événements de commande, Outbox et consommateurs

## 1. Périmètre

Le flux Kafka découple les traitements secondaires du parcours HTTP de création d'une commande. PostgreSQL reste la source de vérité des commandes et du stock ; Kafka transporte les événements versionnés.

Le premier événement est `order.created`, publié dans `orders.created.v1`. Son payload minimal ne contient ni sujet OIDC, ni jeton, ni donnée personnelle du client. L'identifiant `aggregate_id` sert de clé Kafka pour regrouper les événements d'une même commande sur une même partition.

Le broker local est Apache Kafka 4.4.0 en mode KRaft combiné broker/controller, avec un seul nœud et réplication de facteur 1. Il sert uniquement au développement et à la CI, pas à démontrer la haute disponibilité. La cible hébergée reste un cluster Kafka opéré par Strimzi sur K3s, avec des brokers/réplicas indépendants, TLS, authentification et ACL.

## 2. Architecture et garanties

1. FastAPI crée la commande, réserve le stock et insère `order.created` dans `outbox_events` dans une seule transaction PostgreSQL.
2. `outbox-relay` sélectionne les lignes non publiées avec `FOR UPDATE SKIP LOCKED`, puis publie dans `orders.created.v1` avec `aggregate_id` comme clé et renseigne `published_at` seulement après l'accusé Kafka.
3. En cas d'échec, le relais conserve l'événement dans PostgreSQL, incrémente `attempts`, renseigne `last_error` et programme `next_attempt_at` avec un backoff exponentiel borné. Kafka indisponible ne bloque donc pas une nouvelle commande.
4. `order-audit-consumer` lit le topic principal et le topic de reprise avec le consumer group `pme-order-audit-v1`. Il stocke le résultat dans `order_event_audit`, dont `event_id` est la clé primaire.
5. Le consumer commit manuellement l'offset après écriture durable, ou après publication confirmée vers le topic de reprise ou la DLQ.

La livraison est **au moins une fois**. Un arrêt après l'accusé Kafka mais avant le commit PostgreSQL peut produire une seconde livraison ; la table d'audit absorbe ce doublon via la clé unique `event_id`. Il ne faut pas présenter l'ensemble PostgreSQL + Kafka comme du exactly-once.

## 3. Topics

| Topic | Usage | Partitions | Réplication locale | Rétention |
|---|---|---:|---:|---:|
| `orders.created.v1` | Événements de commande | 3 | 1 | 7 jours |
| `orders.created.retry.v1` | Reprises différées | 3 | 1 | 7 jours |
| `orders.created.dlq.v1` | Messages invalides ou épuisés | 3 | 1 | 7 jours |

Le topic retry porte les headers `x-retry-attempt` et `x-retry-after-ms`. Le nombre de reprises est borné à cinq ; au-delà, le message est envoyé vers la DLQ. Une erreur de publication vers retry ou DLQ ne valide pas l'offset source : Kafka doit confirmer l'envoi avant le commit.

La configuration locale est volontairement mono-broker ; les facteurs de réplication et `min.insync.replicas` de la cible HA seront redéfinis avec Strimzi.

## 4. Démarrage local

Le profil Kafka est optionnel et ne démarre pas avec le Compose standard. Commencer par démarrer les services usuels, puis appliquer les migrations :

```bash
docker compose up --build --detach
docker compose exec -T api alembic upgrade head
```

Démarrer ensuite le broker, créer les topics et lancer les deux workers :

```bash
docker compose --profile kafka up --detach kafka kafka-topics-init outbox-relay order-audit-consumer
docker compose --profile kafka ps
```

Le broker expose uniquement `127.0.0.1:9092` sur l'hôte. Dans le réseau Compose, les workers se connectent à `kafka:19092`. Aucun listener Kafka n'est exposé sur une interface réseau publique.

## 5. Vérifier les messages

Lister les topics :

```bash
docker compose exec kafka kafka-topics.sh --bootstrap-server kafka:19092 --list
```

Décrire le topic de commandes :

```bash
docker compose exec kafka kafka-topics.sh --bootstrap-server kafka:19092 --describe --topic orders.created.v1
```

Lire quelques événements avec un groupe de diagnostic indépendant :

```bash
docker compose exec kafka kafka-console-consumer.sh \
  --bootstrap-server kafka:19092 \
  --topic orders.created.v1 \
  --from-beginning \
  --property print.key=true \
  --max-messages 5
```

Inspecter la DLQ :

```bash
docker compose exec kafka kafka-console-consumer.sh \
  --bootstrap-server kafka:19092 \
  --topic orders.created.dlq.v1 \
  --from-beginning \
  --property print.key=true
```

Les commandes workers et leurs métriques sont visibles séparément :

- Relais Outbox : `http://localhost:9108/metrics`
- Consommateur audit : `http://localhost:9109/metrics`

Les métriques comprennent le backlog Outbox, les événements publiés, les échecs de publication, les événements traités, les doublons, les reprises, les messages en DLQ et le retard estimé par partition.

## 6. Reprise et arrêt

Pour simuler une interruption du broker, arrêter uniquement le service Kafka :

```bash
docker compose stop kafka
```

Les commandes HTTP continuent à écrire les événements dans PostgreSQL. Le relais enregistre ses tentatives différées et reprend la publication après redémarrage du broker :

```bash
docker compose start kafka
docker compose --profile kafka restart kafka-topics-init outbox-relay order-audit-consumer
```

Le broker et les workers peuvent être arrêtés sans supprimer le volume :

```bash
docker compose stop outbox-relay order-audit-consumer kafka-topics-init kafka
```

Ne pas utiliser `docker compose down --volumes` si les données Kafka et PostgreSQL doivent être conservées.

Les lignes Outbox publiées ne sont pas encore purgées automatiquement. Une politique de rétention et de purge supervisée reste à définir avant une utilisation longue durée.

## 7. Sécurité et limites

- En local, le listener hôte est lié à loopback et le broker n'accepte les connexions que sur le réseau privé Compose. Le mode PLAINTEXT de ce profil n'est pas une configuration de production.
- Ne pas réutiliser les réglages mono-nœud en environnement hébergé.
- Sur K3s, utiliser Strimzi avec TLS, authentification, ACL dédiées par utilisateur/topic/consumer group, NetworkPolicies et secrets gérés hors Git.
- Les workers réutilisent l'image API GHCR ; la CD publie les mêmes artefacts API, frontend, PostgreSQL, Keycloak et Grafana après CI/Security sur le même SHA. L'image officielle du broker est scannée par Trivy, mais n'est pas republiée comme package applicatif PME.
- Ce lot ne déploie pas de cluster K3s, ne configure pas encore la sécurité TLS/ACL Kafka de production et ne réalise pas de reprise inter-cluster.
