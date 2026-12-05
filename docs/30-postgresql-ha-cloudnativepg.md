# PostgreSQL HA avec CloudNativePG et Barman Cloud

**État :** manifests déclaratifs et procédures préparés ; aucun cluster PostgreSQL hébergé n'a encore été créé.  
**Issue de suivi :** [#93 — Déployer K3s HA et les services de données](https://github.com/ramsses-tining/petite-maison-epouvante/issues/93)

Cette tranche complète le bootstrap K3s HA de la PR #130. Elle ne modifie pas le StatefulSet mono-instance du laboratoire local `deploy/k8s/overlays/demo` : ce dernier reste un environnement de démonstration, pas un service PostgreSQL HA.

## 1. Cible livrée dans le dépôt

- CloudNativePG 1.30.2, compatible avec Kubernetes 1.36.
- PostgreSQL 18.7, image officielle minimal-trixie épinglée par digest.
- Trois instances CNPG (une primaire et deux réplicas).
- Anti-affinité obligatoire et répartition stricte sur trois zones.
- StorageClass CSI externe attendue : `pme-ha-block`.
- Barman Cloud Plugin 0.16.0 pour les sauvegardes physiques et l'archivage continu des WAL.
- Sauvegarde de base quotidienne à 02:00 et rétention objet de 30 jours.
- Deux objets `ObjectStore` distincts : droits d'écriture pour les instances PostgreSQL, droits de lecture pour une restauration.
- Exemple de restauration vers un nouveau Cluster, séparé du Kustomization de production.

La configuration initiale est asynchrone, car le RPO n'a pas encore été validé. La bascule automatique n'est pas une garantie de perte de données nulle. Un mode synchrone pourra être activé après accord sur le RPO/RTO et mesure de l'impact sur la disponibilité et la latence.

## 2. Versions et composants

| Composant | Version |
|---|---:|
| K3s / Kubernetes | 1.36.x |
| cert-manager | 1.21.3 |
| CloudNativePG | 1.30.2 |
| PostgreSQL | 18.7 |
| Barman Cloud Plugin | 0.16.0 |

Le manifeste cert-manager est téléchargé depuis la release 1.21.3 et vérifié par SHA-256. Le manifeste CloudNativePG est téléchargé depuis le commit Git immuable du tag v1.30.2 ; l'image du contrôleur est remplacée par une référence OCI digest-pinnée. Le manifeste publié du Barman Cloud Plugin v0.16.0 est vérifié par SHA-256 avant application ; l'image du contrôleur est également épinglée par digest. La référence du sidecar PostgreSQL reste celle fournie dans l'artefact de release vérifié : ne pas la remplacer séparément, car le sidecar doit rester compatible avec la version du plugin.

Références amont :
- [CloudNativePG 1.30 — installation](https://cloudnative-pg.io/documentation/1.30/installation_upgrade/)
- [CloudNativePG — versions supportées](https://cloudnative-pg.io/docs/devel/supported_releases/)
- [Barman Cloud Plugin 0.16.0 — installation](https://cloudnative-pg.io/plugin-barman-cloud/docs/installation/)
- [Barman Cloud Plugin — utilisation](https://cloudnative-pg.io/plugin-barman-cloud/docs/usage/)
- [Barman Cloud Plugin — fournisseurs de stockage objet](https://cloudnative-pg.io/plugin-barman-cloud/docs/object_stores/)
- [cert-manager 1.21.3 — release](https://github.com/cert-manager/cert-manager/releases/tag/v1.21.3)

## 3. Pré-requis bloquants

Ne déployer cette couche que sur le vrai cluster K3s HA, après vérification de ces conditions :

1. Kubernetes/K3s 1.36.x, API accessible et contrôle etcd `/readyz?verbose` à `ok`.
2. Trois serveurs `pme.io/role=control-plane` Ready dans trois zones distinctes, plus au moins trois workers `pme.io/role=worker` Ready et planifiables couvrant ces mêmes zones.
3. StorageClass `pme-ha-block` créée par le CSI choisi avec `volumeBindingMode: WaitForFirstConsumer`, `reclaimPolicy: Retain`, expansion activée et réplication/durabilité documentées par le fournisseur.
4. Stockage objet externe au cluster, avec chiffrement en transit et au repos, versioning, lifecycle et idéalement Object Lock.
5. Les identifiants S3 d'écriture et lecture sont créés depuis le coffre de secrets. Ils ne doivent jamais être commités.
6. RPO, RTO, région, budget et politique de rétention confirmés.

**Ne pas utiliser `local-path` pour PostgreSQL.** Un PVC local reste lié à son nœud. La réplication PostgreSQL ne remplace pas la durabilité du volume primaire ; les volumes doivent être fournis par un CSI adapté à la topologie réelle.

Le manifeste ne crée volontairement pas la StorageClass. Sa configuration dépend du fournisseur et de la région d'hébergement. La valeur `pme-ha-block` est un contrat d'intégration, pas le nom d'un CSI générique.

### Contexte Kubernetes obligatoire

Avant toute commande qui contacte un cluster, liste les contextes disponibles puis sélectionne explicitement celui de la cible HA approuvée :

```bash
kubectl config get-contexts
export PME_KUBE_CONTEXT="<nom-exact-du-contexte-k3s-ha-approuve>"
```

Les installateurs, préflights et scripts d'application refusent de démarrer sans cette variable. Ils passent tous `--context "$PME_KUBE_CONTEXT"` à kubectl et ne modifient jamais le contexte actif du poste.

## 4. Installer les opérateurs

Sur une machine d'administration disposant de `kubectl`, `curl`, `sha256sum` et d'un accès au cluster :

```bash
bash scripts/install_k3s_data_operators.sh
```

Le script :
- exécute d'abord `scripts/preflight_k3s_storage.sh`, qui vérifie le socle K3s HA puis l'enregistrement du CSIDriver sur les trois workers et la cohérence de la topologie CSI ;
- vérifie que l'API du cluster répond et que la version est Kubernetes 1.36.x ;
- télécharge et vérifie le manifeste cert-manager ;
- installe CloudNativePG depuis le commit v1.30.2 épinglé ;
- vérifie et installe le manifeste publié de Barman Cloud Plugin 0.16.0 ;
- attend les CRD et les Deployments.

Il ne crée ni PVC, ni StorageClass, ni bucket, ni identifiants, ni Cluster PostgreSQL. L'opérateur CNPG et le plugin sont installés dans `cnpg-system`.

## 5. Préparer les secrets (hors Git)

Le namespace `pme-data` est créé par les manifests. Pour initialiser les identifiants applicatifs, créer le Secret CNPG attendu avec les clés `username` et `password`. Les fichiers doivent être matérialisés temporairement depuis le coffre, avec des permissions restrictives (répertoire 0700, fichiers 0600). Ne passe jamais les valeurs avec `--from-literal`, dans une variable exportée ou dans l'historique shell :

~~~bash
: "${PME_SECRET_FILES_DIR:?Fournis le répertoire temporaire alimenté depuis le coffre}"
kubectl --context "$PME_KUBE_CONTEXT" create namespace pme-data
kubectl --context "$PME_KUBE_CONTEXT" create secret generic pme-postgres-app -n pme-data \
  --from-file=username="$PME_SECRET_FILES_DIR/postgres-username" \
  --from-file=password="$PME_SECRET_FILES_DIR/postgres-password"
~~~

Créer deux secrets distincts pour le stockage objet à partir des fichiers du coffre. La clé de restauration ne doit avoir que des droits de lecture sur le préfixe de backup/WAL ; la clé d'écriture doit avoir les droits d'archivage nécessaires et être limitée au préfixe PostgreSQL :

```bash
kubectl --context "$PME_KUBE_CONTEXT" create secret generic pme-postgres-s3-write -n pme-data \
  --from-file=ACCESS_KEY_ID="$PME_SECRET_FILES_DIR/s3-write-access-key-id" \
  --from-file=ACCESS_SECRET_KEY="$PME_SECRET_FILES_DIR/s3-write-access-secret-key"

kubectl --context "$PME_KUBE_CONTEXT" create secret generic pme-postgres-s3-read -n pme-data \
  --from-file=ACCESS_KEY_ID="$PME_SECRET_FILES_DIR/s3-read-access-key-id" \
  --from-file=ACCESS_SECRET_KEY="$PME_SECRET_FILES_DIR/s3-read-access-secret-key"
```

Pour la production, préfère External Secrets/Secrets Store CSI ou une injection depuis le gestionnaire de secrets du fournisseur plutôt que de conserver des clés durables dans les commandes d'administration. Si le fournisseur S3-compatible n'est pas AWS S3, configure `endpointURL` (et le style d'adressage si nécessaire) dans les deux ressources `ObjectStore`.

Modifier `deploy/k3s/postgres-ha/object-stores.yaml` et remplacer `REPLACE-BUCKET` par le bucket réel. Ne pas mettre les clés d'accès dans ce fichier.

## 6. Vérifier les pré-requis et appliquer

Lancer le préflight sans mutation :

```bash
PME_KUBE_CONTEXT="$PME_KUBE_CONTEXT" bash scripts/preflight_k3s_storage.sh
PME_KUBE_CONTEXT="$PME_KUBE_CONTEXT" bash scripts/preflight_k3s_postgres_ha.sh
```

Le script commun `scripts/preflight_k3s_storage.sh` contrôle la version API, l'état etcd, les trois serveurs control-plane, trois workers sur les mêmes trois zones et la StorageClass `pme-ha-block` (`WaitForFirstConsumer`, `Retain`, expansion). Il refuse `rancher.io/local-path`. Le wrapper PostgreSQL relance ce contrôle avant ses opérations spécifiques.

Après création du bucket, configuration des secrets et validation des paramètres fournisseur :

```bash
bash scripts/apply_k3s_postgres_ha.sh
```

Le script recontrôle les prérequis, vérifie les clés des Secrets et refuse les placeholders encore présents avant `kubectl apply -k`.

Le service d'écriture CNPG est `pme-postgres-ha-rw.pme-data.svc` (port 5432). Le service de lecture est `pme-postgres-ha-ro.pme-data.svc`. Les applications ne doivent jamais se connecter directement à un Pod ou à l'adresse d'une instance.

## 7. Contrôles après déploiement

```bash
kubectl --context "$PME_KUBE_CONTEXT" get nodes -L topology.kubernetes.io/zone
kubectl --context "$PME_KUBE_CONTEXT" get storageclass pme-ha-block
kubectl --context "$PME_KUBE_CONTEXT" get cluster,objectstore,scheduledbackup -n pme-data
kubectl --context "$PME_KUBE_CONTEXT" get pods,pvc -n pme-data -o wide
kubectl --context "$PME_KUBE_CONTEXT" cnpg status -n pme-data pme-postgres-ha
```

Critères attendus :
- CNPG affiche trois instances, une primaire et deux réplicas sains ;
- chaque Pod PostgreSQL réside sur un nœud et une zone distincts ;
- trois PVC sont Bound par la StorageClass CSI attendue ;
- l'archivage WAL Barman est opérationnel ;
- le ScheduledBackup est créé et produit une sauvegarde physique ;
- les métriques/alertes de CNPG sont intégrées à la supervision privée.

Une ressource `Cluster` acceptée par l'API ne constitue pas un test de disponibilité, et un statut backup « completed » ne prouve pas qu'une restauration fonctionne.

## 8. Déclencher une sauvegarde manuelle

Avec le plugin kubectl CNPG installé :

```bash
kubectl --context "$PME_KUBE_CONTEXT" cnpg backup -n pme-data pme-postgres-ha \
  --method=plugin \
  --plugin-name=barman-cloud.cloudnative-pg.io
```

Vérifier le résultat via `kubectl --context "$PME_KUBE_CONTEXT" get backups -n pme-data` et vérifier dans le bucket la présence de la sauvegarde de base et des WAL archivés. Le cycle quotidien reste géré par `ScheduledBackup`.

## 9. Restaurer dans un nouveau cluster

Le manifeste `deploy/k3s/postgres-ha/recovery/cluster-restore-example.yaml` est séparé du déploiement normal. Il ne sera jamais appliqué par `kubectl --context "$PME_KUBE_CONTEXT" apply -k deploy/k3s/postgres-ha`.

Avant une restauration :
- vérifier que le bucket contient un base backup complet et une chaîne WAL continue ;
- vérifier l'accès lecture seule au bucket ;
- modifier la cible PITR si une heure précise est attendue ;
- choisir un nom de cluster et une capacité de volume distincts ;
- restaurer dans un namespace/réseau isolé, sans faire pointer les applications dessus.

```bash
kubectl --context "$PME_KUBE_CONTEXT" apply -k deploy/k3s/postgres-ha/recovery
kubectl --context "$PME_KUBE_CONTEXT" get cluster,pods,pvc -n pme-data
kubectl --context "$PME_KUBE_CONTEXT" cnpg status -n pme-data pme-postgres-restore
```

Après validation fonctionnelle et cohérence des données, basculer le service applicatif de manière contrôlée. Ne jamais restaurer par-dessus le cluster source pendant un exercice.

## 10. Tests PRA restant à exécuter sur l'infrastructure réelle

- Perte du nœud qui héberge la primaire ; vérifier la promotion et la reconnexion.
- Perte d'un nœud secondaire ; vérifier que le quorum/les écritures suivent la politique de réplication.
- Perte d'une zone : vérifier l'impossibilité de placer les Pods dans une zone restante et le comportement opérationnel prévu.
- Sauvegarde manuelle puis restauration complète dans un nouveau cluster.
- PITR à un instant choisi et vérification métier des tables/commandes/stock.
- Expiration/rétention, droits lecture seule, versioning et Object Lock côté bucket.
- Mesurer le RPO et le RTO réellement obtenus, ne pas les déduire de la configuration.

Cette PR fournit les manifests, les contrôles et les procédures ; elle ne prétend pas avoir exécuté ces tests sur une infrastructure qui n'est pas encore sélectionnée/provisionnée.

## 11. Limites et décisions ouvertes

- La réplication est initialement asynchrone jusqu'à validation d'un objectif RPO.
- Les trois workers doivent réellement être trois domaines de panne, pas trois VM sur un seul hôte physique.
- La StorageClass CSI, la réplication bloc, le bucket, les clés, la rétention légale et la région restent dépendants du fournisseur.
- Le stockage objet doit être hors du cluster et de préférence dans un compte/contrôle d'accès distinct.
- La taille de 20Gi et les requests/limits sont des valeurs de démarrage à ajuster après mesure de charge.

Aucune issue de livraison globale #93 ne doit être fermée avant les bascules réelles et une restauration/PITR vérifiée.


## 12. Contrôle CSI après provisionnement

Avant l'installation des opérateurs et avant l'application du cluster PostgreSQL, exécuter **scripts/preflight_k3s_storage.sh** : il vérifie l'enregistrement du pilote CSI sur les trois workers ainsi que la correspondance des domaines topologiques. Après l'application de PostgreSQL et Kafka, exécuter **scripts/verify_k3s_storage_runtime.sh** pour contrôler les trois PVC PostgreSQL et les six PVC Kafka, leurs PV CSI et la politique **Retain**.

Le postflight ne crée aucun volume de test. Il constate les PVC déjà créés par CNPG et Strimzi. Les étapes, les prérequis et les limites sont décrits dans [docs/35-stockage-csi-ha-et-recette.md](35-stockage-csi-ha-et-recette.md).
