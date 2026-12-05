# Workers applicatifs sur K3s — Outbox et audit Kafka

Date : 5 décembre 2026  
Statut : manifests, synchronisation des Secrets et préflight préparés ; aucun worker n'a encore été appliqué à un cluster hébergé  
Issues : [#93 — K3s HA](https://github.com/ramsses-tining/petite-maison-epouvante/issues/93), [#104 — Transactional Outbox](https://github.com/ramsses-tining/petite-maison-epouvante/issues/104)

## 1. Périmètre de cette tranche

Cette tranche raccorde les deux processus Kafka Python existants à la cible K3s :

- outbox-relay : lit les événements PostgreSQL en attente et les publie dans orders.created.v1 ;
- order-audit-consumer : consomme le topic principal et le topic retry, enregistre l'audit de façon idempotente et publie les erreurs durables dans la DLQ.

Chaque worker dispose de deux replicas. Le consommateur utilise un consumer group partagé et les trois partitions définies par Strimzi. Le relais utilise les verrous PostgreSQL SKIP LOCKED déjà présents pour que plusieurs instances puissent traiter des agrégats distincts.

Cette PR ne déploie pas encore l'API, le frontend ni Keycloak en mode production. L'URL publique de l'émetteur OIDC, le service Keycloak de production et l'Ingress ne sont pas encore décidés. Le laboratoire pme-demo de deploy/k8s/overlays/demo reste séparé et inchangé.

**Les manifests décrivent une cible ; ils ne constituent pas une preuve de connexion réelle.** Le préflight d'application exige les ressources Kafka, CNPG, Secrets, workers planifiables et domaines de panne attendus.

## 2. Versions et image applicative

L'image API multi-architecture (linux/amd64 et linux/arm64) est celle publiée par le workflow CD - Publication des images de développement après la fusion de la PR #136, depuis le commit `c26f973fe96d584f9ec87682a6a2c77d053ed122` :

- tag de traçabilité : `sha-c26f973fe96d584f9ec87682a6a2c77d053ed122` ;
- image API : `ghcr.io/ramsses-tining/petite-maison-epouvante-api` ;
- digest OCI : `sha256:dacef1c8cd368cc3d606394c16f9795e135de395c46e18fc0435f538799a1371` ;
- provenance de build attestée par GitHub Actions.

Les deux Deployments épinglent exactement cette référence `tag@digest`. Le tag SHA facilite la traçabilité ; le digest reste la référence utilisée par Kubernetes.

Les deux workers utilisent la même image immuable avec des commandes différentes. Aucun tag mobile develop ou latest n'est référencé dans les Deployments. Lorsqu'une nouvelle version du code sera fusionnée et publiée, le tag SHA et le digest devront être mis à jour ensemble.

## 3. Architecture des namespaces et des flux

| Origine | Destination | Port | Usage |
|---|---|---:|---|
| pme-app | pme-messaging | TCP 9093 | Kafka interne, TLS/SCRAM |
| pme-app | pme-data | TCP 5432 | Service PostgreSQL CNPG RW |
| pme-app | kube-system | UDP/TCP 53 | Résolution DNS Kubernetes |
| Nœud Kubernetes (kubelet) | Pods workers pme-app | TCP 9108 | Probes HTTP startup/readiness/liveness ; aucun Service n'expose ce port |
| pme-observability | pme-app | TCP 9109 | Scrape des métriques du consommateur |

Le NetworkPolicy de cette tranche limite l'egress des Pods applicatifs au DNS, à Kafka et au service PostgreSQL. Il ne rend pas les métriques publiquement accessibles et ne crée aucun Ingress ou LoadBalancer. Les règles Strimzi autorisent déjà le namespace pme-app sur le listener TLS 9093.

Les Services Kafka et PostgreSQL ciblés sont :

- pme-kafka-kafka-bootstrap.pme-messaging.svc.cluster.local:9093 ;
- pme-postgres-ha-rw.pme-data.svc.cluster.local:5432.

PostgreSQL reste la source de vérité. Les workers ne se connectent jamais directement à un Pod PostgreSQL, mais au service RW géré par CloudNativePG.

## 4. Secrets et identités techniques

### Kafka

La configuration publique est chargée depuis pme-kafka-client-config. Les deux utilisateurs Strimzi sont distincts :

- Outbox : pme-outbox-relay, Secret cible pme-kafka-outbox-relay ;
- consommateur : pme-order-audit-consumer, Secret cible pme-kafka-order-audit-consumer ;
- CA TLS commune : pme-kafka-cluster-ca.

Les Secrets sont montés en lecture seule sous /var/run/secrets/kafka. Le mot de passe reste lu depuis le fichier prévu par kafka-python ; il n'est pas injecté dans l'environnement du conteneur. Les ACL définies dans deploy/k3s/kafka-ha/users.yaml donnent uniquement les droits nécessaires à chaque processus.

### PostgreSQL

CNPG crée le Secret source pme-postgres-app dans pme-data, avec les clés username et password. Kubernetes ne permet pas de monter directement un Secret d'un namespace dans un autre. Le script scripts/sync_k3s_postgres_client_secret.sh copie uniquement ces deux clés vers un Secret du même nom dans pme-app.

Le script :

- exige le contexte Kubernetes explicite PME_KUBE_CONTEXT ;
- utilise umask 077, set +x et des fichiers temporaires supprimés en sortie ;
- ne passe aucun mot de passe via --from-literal ;
- ne journalise ni les valeurs, ni le document JSON du Secret ;
- peut être relancé après rotation du mot de passe CNPG.

Le client PostgreSQL actuel reçoit POSTGRES_USER et POSTGRES_PASSWORD par secretKeyRef. Le passage à une lecture POSTGRES_PASSWORD_FILE et la vérification stricte du certificat PostgreSQL seront traités dans une tranche dédiée ; ne pas présenter le transport PostgreSQL comme mTLS dans cette version.

## 5. Sécurité des Pods et résilience

Les Deployments ont les caractéristiques suivantes :

| Paramètre | Outbox | Audit consumer |
|---|---:|---:|
| Replicas | 2 | 2 |
| CPU demandé | 100m | 100m |
| Mémoire demandée | 128Mi | 128Mi |
| CPU maximum | 500m | 500m |
| Mémoire maximum | 512Mi | 512Mi |
| Arrêt gracieux | 60 s | 60 s |
| Secret SCRAM | dédié | dédié |
| CA Kafka | lecture seule | lecture seule |
| PDB | minAvailable: 1 | minAvailable: 1 |

Les Pods sont non-root, utilisent RuntimeDefault, désactivent l'escalade de privilèges, suppriment toutes les Linux capabilities et ont un système de fichiers racine en lecture seule. Seul /tmp est fourni via un emptyDir borné.

Une contrainte de répartition stricte exige au moins deux zones de disponibilité pour les deux replicas applicatifs. Avant toute application, le script vérifie aussi le socle HA complet : trois serveurs control-plane/etcd et trois workers répartis sur trois zones, via `scripts/preflight_k3s_ha.sh`. Cette tranche ne doit pas être appliquée au laboratoire K3d mono-nœud.

### Endpoints de santé et probes Kubernetes

Le serveur HTTP dédié des workers écoute sur le port 9108, indépendamment du serveur de métriques Prometheus du consommateur (9109) :

- `GET /health/live` : heartbeat récent de la boucle métier et absence d'arrêt demandé ;
- `GET /health/ready` : readiness activée uniquement après vérification des dépendances ;
- le serveur ne renvoie aucun détail de secret ou d'erreur interne ; il répond 200 ou 503.

Pour le relais Outbox, le code ne déclare le worker prêt qu'après récupération des métadonnées/partitions du topic Kafka et une itération Outbox PostgreSQL réussie. Pour le consommateur, il faut une affectation non vide du consumer group, une requête PostgreSQL `SELECT 1` réussie et la disponibilité des topics retry et DLQ pour le producteur.

Le heartbeat devient obsolète après 120 secondes sans progression. Le contrôle des dépendances du consommateur est renouvelé toutes les 15 secondes. Lors d'un SIGTERM, le worker retire sa readiness avant de fermer ses clients. Les tests de code couvrent les réponses HTTP 200/503/404, l'expiration du heartbeat et l'arrêt gracieux.

Les deux Deployments configurent maintenant trois sondes HTTP sur le port nommé `health` (9108) :

| Sonde | Endpoint | Période | Timeout | Seuil |
|---|---|---:|---:|---:|
| startup | `/health/live` | 2 s | 2 s | 60 échecs |
| readiness | `/health/ready` | 5 s | 2 s | 2 échecs |
| liveness | `/health/live` | 20 s | 2 s | 3 échecs |

Le `startupProbe` laisse jusqu'à 120 secondes au worker pour démarrer. Tant que les dépendances ne sont pas prêtes, la readiness reste à 503 sans faire redémarrer le processus. La liveness contrôle la progression du heartbeat. Le consommateur conserve son port métriques 9109 ; son Service continue d'exposer uniquement ce port.

**Image et probes sont désormais cohérentes dans les manifests** : ils épinglent la référence GHCR `sha-c26f973fe96d584f9ec87682a6a2c77d053ed122@sha256:dacef1c8cd368cc3d606394c16f9795e135de395c46e18fc0435f538799a1371`. La CI valide cette référence et les paramètres des sondes, mais aucun worker n'a encore été appliqué sur un cluster K3s hébergé.

## 6. Pré-requis bloquants

Avant toute application sur un cluster HA réel :

1. K3s/Kubernetes HA opérationnel : trois serveurs control-plane/etcd Ready et trois workers Ready/planifiables dans les trois mêmes zones ;
2. Strimzi et Kafka pme-kafka Ready dans pme-messaging ;
3. KafkaUsers pme-outbox-relay et pme-order-audit-consumer Ready ;
4. CloudNativePG pme-postgres-ha opérationnel et trois Pods Ready dans pme-data ;
5. StorageClass et stockage objet conformes au guide PostgreSQL HA (30-postgresql-ha-cloudnativepg.md) ;
6. Secret PostgreSQL pme-postgres-app créé depuis le coffre, dans pme-data ;
7. secrets Kafka client synchronisés dans pme-app ;
8. aucun placeholder de fournisseur n'est requis pour les deux workers ; le cluster, les zones et le stockage doivent néanmoins avoir été validés.

Ne pas créer de VM, bucket, volume ou service payant à partir de cette seule PR.

## 7. Contrôles et application explicite

Depuis un poste d'administration avec les outils kubectl, python3, PyYAML et le dépôt à jour, sélectionne d'abord le contexte HA exact. Ne te repose pas sur le contexte kubectl actif :

~~~bash
kubectl config get-contexts
export PME_KUBE_CONTEXT="<nom-exact-du-contexte-k3s-ha-approuve>"
~~~

~~~bash
python3 scripts/check_k3s_app_runtime.py

PME_KUBE_CONTEXT=<contexte-ha-approuve> \
  bash scripts/sync_k3s_kafka_client_secrets.sh

PME_KUBE_CONTEXT=<contexte-ha-approuve> \
  bash scripts/sync_k3s_postgres_client_secret.sh

PME_KUBE_CONTEXT=<contexte-ha-approuve> \
  bash scripts/apply_k3s_app_runtime.sh
~~~

Le script d'application exécute d'abord le préflight HA commun, puis vérifie :

- le quorum etcd, les trois serveurs et les trois workers répartis sur trois zones ;
- l'existence d'au moins deux workers schedulables dans deux zones pour les replicas applicatifs ;
- l'état Ready du cluster Kafka et des deux KafkaUsers Strimzi ;
- la disponibilité des Pods PostgreSQL CNPG ;
- la présence de la ConfigMap et des quatre Secrets attendus dans pme-app ;
- le rendu statique de la couche app-runtime ;
- le succès des deux rollouts Kubernetes.

Les scripts de synchronisation Kafka et PostgreSQL utilisent le même contexte PME_KUBE_CONTEXT. Aucun kubectl config use-context n'est nécessaire et le contexte actif n'est pas modifié.

Les commandes kubectl get secret -o yaml, kubectl describe secret, printenv ou l'affichage du contenu de .local sont à proscrire.

## 8. Recette réelle après déploiement

La CI valide les schémas Kubernetes, les contraintes des manifests, les références d'image par digest, les montages read-only, le cloisonnement réseau et la syntaxe des scripts. Elle ne possède pas les Secrets réels et ne déploie pas un cluster hébergé.

Sur la cible approuvée, la recette restera à exécuter :

1. vérifier les deux Deployments, les quatre Pods Ready et leur placement sur deux zones distinctes ;
2. consulter les logs sans afficher de credentials ; confirmer les connexions au service CNPG et au listener Kafka ;
3. créer une commande de test, vérifier sa ligne Outbox, sa publication et son enregistrement d'audit ;
4. redémarrer un Pod Outbox et un Pod consumer ; vérifier que la reprise ne perd pas d'événement ;
5. injecter un doublon event_id et confirmer l'idempotence ;
6. provoquer un échec de traitement contrôlé, vérifier retries puis DLQ ;
7. tester un mot de passe SCRAM erroné et vérifier que la connexion échoue sans exposer de secret ;
8. vérifier les refus ACL : le relais ne doit pas lire la DLQ ou publier dans les topics retry ; le consumer ne doit pas lire un topic non autorisé ni accéder à un autre consumer group ;
9. vérifier que le consumer lag, les événements traités, retries, doublons et DLQ remontent dans Prometheus/Grafana ;
10. effectuer la rotation d'un Secret puis redémarrer uniquement le worker concerné.

Les tests négatifs doivent utiliser des identités ou Pods de recette dédiés ; ne pas remplacer le mot de passe des Deployments actifs pendant que des événements métier sont en cours.

## 9. Limites restantes

- API, frontend, Keycloak production, Ingress et DNS ne sont pas inclus.
- Le TLS PostgreSQL côté client et la lecture POSTGRES_PASSWORD_FILE restent à traiter.
- Les probes applicatives sont déclarées et validées statiquement ; leur comportement en cluster HA hébergé reste à vérifier après mise à disposition de l'infrastructure et des Secrets.
- Aucun test de connexion, ACL, panne ou redémarrage n'a été exécuté sur un cluster réel.
- L'issue #93 reste ouverte jusqu'aux tests HA, sauvegarde et restauration réellement effectués.

La configuration Compose et le laboratoire K3d mono-nœud demeurent inchangés.
