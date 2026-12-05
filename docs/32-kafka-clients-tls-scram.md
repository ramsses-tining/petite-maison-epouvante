# Clients Kafka Python sécurisés avec TLS et SCRAM

Date : 5 décembre 2026  
Statut : configuration cliente et synchronisation des Secrets préparées ; aucun worker K3s réel n'a encore été déployé  
Dépendances : [Kafka HA Strimzi](31-kafka-ha-strimzi.md), [architecture K3s](29-k3s-ha-architecture.md), issue [#104 — Transactional Outbox](https://github.com/ramsses-tining/petite-maison-epouvante/issues/104)

## 1. Objectif et périmètre

Les workers Python utilisent maintenant une fabrique Kafka partagée qui prend en charge les deux profils :
- Compose et le laboratoire pme-demo gardent PLAINTEXT par défaut, afin de préserver le broker de développement local ;
- la cible Strimzi/K3s utilise SASL_SSL avec SCRAM-SHA-512, valide la CA du cluster et vérifie le nom DNS du broker.

Le relais Outbox, le consommateur d'audit et le smoke test de publication utilisent cette configuration commune. Le comportement métier ne change pas : publication idempotente avec acks=all, commit manuel après traitement durable, retries/DLQ et livraison au moins une fois.

La couche deploy/k3s/kafka-clients prépare le namespace pme-app et une ConfigMap non sensible. Le script scripts/sync_k3s_kafka_client_secrets.sh récupère les trois informations nécessaires depuis Strimzi et les copie dans le namespace client. Les Deployments des deux workers sont maintenant décrits dans deploy/k3s/app-runtime ; leur préparation et leur procédure d'application sont documentées dans docs/34-k3s-workers-applicatifs.md. Aucun worker n'a encore été déployé sur un cluster hébergé. L'API et Keycloak production restent hors du périmètre de cette tranche.

## 2. Contrat Kafka côté Python

Les variables non secrètes de la cible K3s sont fournies par pme-kafka-client-config :
- KAFKA_BOOTSTRAP_SERVERS=pme-kafka-kafka-bootstrap.pme-messaging.svc.cluster.local:9093 ;
- KAFKA_SECURITY_PROTOCOL=SASL_SSL ;
- KAFKA_SASL_MECHANISM=SCRAM-SHA-512 ;
- KAFKA_SSL_CA_FILE=/var/run/secrets/kafka/tls/ca.crt ;
- KAFKA_SASL_CREDENTIALS_FILE=/var/run/secrets/kafka/auth/password ;
- topics orders.created.v1, orders.created.retry.v1, orders.created.dlq.v1 et consumer group pme-order-audit-v1.

L'identifiant n'est pas partagé entre les workers :
- le relais utilise KAFKA_SASL_USERNAME=pme-outbox-relay ;
- le consommateur utilise KAFKA_SASL_USERNAME=pme-order-audit-consumer.

La fabrique refuse les protocoles autres que PLAINTEXT et SASL_SSL, ainsi que les mécanismes autres que SCRAM-SHA-512 en mode sécurisé. Le mot de passe doit être lu depuis KAFKA_SASL_CREDENTIALS_FILE. La variable KAFKA_SASL_PASSWORD en clair est explicitement rejetée. Le fichier CA est chargé par le contexte TLS et la vérification du nom du broker reste activée (ssl_check_hostname=True).

Aucun mot de passe, contenu de Secret ou JAAS complet n'est écrit dans Git, une ConfigMap, un argument de processus ou les logs de l'application. Le username n'est pas un secret et reste défini explicitement par le Deployment correspondant.

## 3. Origine et distribution des Secrets Strimzi

Après que le User Operator a reconcilié les ressources KafkaUser, Strimzi crée un Secret dont le nom correspond à celui du KafkaUser. Le champ password contient le mot de passe SCRAM encodé dans le Secret source. Le Cluster Operator crée aussi pme-kafka-cluster-ca-cert, dont le champ ca.crt contient la CA publique utilisée pour vérifier les certificats TLS des brokers.

Les Secrets Kubernetes sont limités à leur namespace : un Pod dans pme-app ne peut pas monter directement les Secrets conservés dans pme-messaging. Le script de synchronisation :
1. applique le namespace et la ConfigMap deploy/k3s/kafka-clients ;
2. attend que Kafka et les deux KafkaUser soient Ready ;
3. lit le certificat ca.crt et les clés password uniquement depuis les Secrets source ;
4. décode ces valeurs dans un répertoire temporaire protégé par umask 077 ;
5. valide la CA localement ;
6. crée/met à jour pme-kafka-cluster-ca, pme-kafka-outbox-relay et pme-kafka-order-audit-consumer dans pme-app via kubectl create secret --from-file ;
7. supprime les fichiers temporaires à la sortie.

Le script ne copie aucun Secret d'administration et ne lit que les clés nécessaires. Ses droits Kubernetes doivent être limités à get sur les Secrets source et create/patch/update sur les trois Secrets cible, ainsi que l'accès en lecture aux ressources Kafka/KafkaUser. Ne lui accorde pas get/list global sur tous les Secrets du cluster si une RBAC ciblée suffit.

### Pré-requis

Le cluster Strimzi doit être Ready et les deux KafkaUser doivent être Ready dans pme-messaging. La CA source attendue est pme-kafka-cluster-ca-cert. Les ressources KafkaUser attendues sont pme-outbox-relay et pme-order-audit-consumer.

## 4. Préparer les Secrets dans le namespace client

Depuis un poste d'administration muni d'un kubeconfig vers la cible approuvée :

~~~bash
kubectl config get-contexts
export PME_KUBE_CONTEXT="<nom-exact-du-contexte-k3s-ha-approuve>"
python3 scripts/check_k3s_kafka_clients.py
PME_KUBE_CONTEXT="$PME_KUBE_CONTEXT" bash scripts/sync_k3s_kafka_client_secrets.sh
~~~

Le script a les paramètres suivants, avec les valeurs cibles par défaut :
- KAFKA_SOURCE_NAMESPACE=pme-messaging ;
- KAFKA_TARGET_NAMESPACE=pme-app ;
- KAFKA_CLUSTER_NAME=pme-kafka ;
- KAFKA_READY_TIMEOUT=900s ;
- PME_KUBE_CONTEXT : contexte Kubernetes cible obligatoire.

Il est idempotent : une exécution après rotation met à jour les Secrets cible avec les nouvelles valeurs. Il n'affiche pas les données des Secrets. Il ne crée ni KafkaUser, ni cluster Kafka, ni volume, ni worker.

Vérifier uniquement les métadonnées et les noms de Secrets sur le contexte HA sélectionné, sans afficher leur contenu :

~~~
kubectl --context "$PME_KUBE_CONTEXT" get configmap pme-kafka-client-config -n pme-app
kubectl --context "$PME_KUBE_CONTEXT" get secrets pme-kafka-cluster-ca pme-kafka-outbox-relay pme-kafka-order-audit-consumer -n pme-app
kubectl --context "$PME_KUBE_CONTEXT" get kafka,kafkauser -n pme-messaging
~~~

Ne pas utiliser kubectl get secret -o yaml, kubectl describe secret, printenv ou une commande shell qui affiche les valeurs en terminal ou les enregistre dans un historique.

## 5. Montage des volumes dans les Deployments workers

Chaque Pod doit charger la ConfigMap et monter un Secret d'authentification distinct. Les chemins sont strictement ceux attendus par la fabrique Python. Les volumes sont en lecture seule.

Exemple pour le relais Outbox :

~~~yaml
envFrom:
  - configMapRef:
      name: pme-kafka-client-config
env:
  - name: KAFKA_SASL_USERNAME
    value: pme-outbox-relay
volumeMounts:
  - name: kafka-cluster-ca
    mountPath: /var/run/secrets/kafka/tls
    readOnly: true
  - name: kafka-auth
    mountPath: /var/run/secrets/kafka/auth
    readOnly: true
volumes:
  - name: kafka-cluster-ca
    secret:
      secretName: pme-kafka-cluster-ca
      items:
        - key: ca.crt
          path: ca.crt
  - name: kafka-auth
    secret:
      secretName: pme-kafka-outbox-relay
      items:
        - key: password
          path: password
~~~

Pour le consommateur d'audit, conserver les mêmes volumes/chemins et remplacer uniquement :
- KAFKA_SASL_USERNAME par pme-order-audit-consumer ;
- secretName du volume kafka-auth par pme-kafka-order-audit-consumer.

Le contrat de montage de cet exemple est maintenant appliqué dans deploy/k3s/app-runtime/workloads.yaml. Les deux Deployments utilisent chacun leur utilisateur SCRAM et leur Secret distinct, tout en conservant les chemins CA/password ci-dessus. Les manifests ont été préparés et validés statiquement par la CI ; ils n'ont pas encore été appliqués à un cluster hébergé. Voir docs/34-k3s-workers-applicatifs.md pour l'ordre d'installation, le Secret PostgreSQL, le préflight et la recette.

## 6. Rotation et reprise

Les clients lisent le fichier de mot de passe lors de leur création. Après rotation du mot de passe KafkaUser ou de la CA :
1. attendre que les ressources Strimzi soient Ready ;
2. relancer `PME_KUBE_CONTEXT="$PME_KUBE_CONTEXT" bash scripts/sync_k3s_kafka_client_secrets.sh` ;
3. redémarrer les Pods relais et consommateur pour reconstruire les clients avec les nouvelles valeurs ;
4. vérifier les logs sans afficher les credentials, les métriques et le consumer lag.

En cas d'indisponibilité Kafka ou d'authentification refusée, le relais ferme son producteur, applique un backoff borné et retente sa connexion. Les événements non confirmés restent dans PostgreSQL Outbox ; aucun marqueur published_at n'est écrit avant l'ACK broker. Le consommateur n'effectue pas de commit offset avant l'écriture durable ou l'ACK de publication vers retry/DLQ. Une erreur de configuration de Secret/CA apparaît au démarrage du client et ne révèle pas le secret.

Ne pas placer les identifiants dans un .env, une commande kubectl set env, des --from-literal, une ConfigMap ou une variable d'environnement en clair. Les fichiers de Secrets projetés peuvent être lus par le compte Unix du conteneur ; applique les permissions et runAsUser convenables sur les prochains Deployments applicatifs.

## 7. Tests et limites

Les tests unitaires couvrent :
- le mode local PLAINTEXT par défaut ;
- la construction des options SASL_SSL/SCRAM depuis des fichiers temporaires ;
- le rejet d'un mot de passe en variable d'environnement ;
- l'absence de fichier password, le fichier vide, CA invalide, mécanisme ou protocole non autorisé ;
- l'injection des options communes dans producteurs, consommateurs et smoke test ;
- le maintien de l'idempotence, acks=all, du commit manuel et de la reprise Outbox.

La CI valide les ressources Kustomize, les Deployments de deploy/k3s/app-runtime, les montages en lecture seule, l'absence de Secret versionné, les références d'image par digest et la syntaxe des scripts de synchronisation/application. **Elle ne prouve pas une connexion à un vrai cluster Strimzi** : les tests d'authentification sans mot de passe, mauvais mot de passe, refus ACL, reprise, retries et DLQ restent à exécuter sur la cible K3s après déploiement.

La livraison reste au moins une fois. L'idempotence du producteur Kafka ne remplace pas la déduplication persistante par event_id, et ne garantit pas un exactement-une-fois global entre PostgreSQL et Kafka.

## 8. Références officielles

- [kafka-python 3.0.13 — KafkaProducer / sécurité SASL et TLS](https://kafka-python.readthedocs.io/en/stable/apidoc/KafkaProducer.html)
- [Strimzi 1.3.1 — documentation de configuration](https://strimzi.io/docs/operators/1.3.1/configuring)
- [Strimzi 1.3.1 — documentation de déploiement et Secrets CA](https://strimzi.io/docs/operators/1.3.1/deploying)
- [Kubernetes — Secrets](https://kubernetes.io/docs/concepts/configuration/secret/)
- [Kubernetes — Montage des volumes Secret](https://kubernetes.io/docs/concepts/configuration/secret/#using-secrets-as-files-from-a-pod)


Complément de déploiement : [Workers applicatifs sur K3s — Outbox et audit Kafka](34-k3s-workers-applicatifs.md).
