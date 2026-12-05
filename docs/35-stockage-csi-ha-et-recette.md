# Stockage CSI HA — contrat, contrôles et recette

Date : 5 décembre 2026  
Statut : contrat et vérificateurs ajoutés ; aucun pilote CSI, volume ou cluster hébergé n'a été installé ou testé  
Suivi : [#93 — déploiement K3s HA](https://github.com/ramsses-tining/petite-maison-epouvante/issues/93), [#102 — architecture cible](https://github.com/ramsses-tining/petite-maison-epouvante/issues/102)

## 1. Objectif et limites

PostgreSQL/CloudNativePG et Kafka/Strimzi demandent des volumes persistants réels. Le dépôt définit le nom de StorageClass **pme-ha-block**, mais ne choisit pas le fournisseur, ne crée pas cette classe et n'installe aucun pilote CSI.

Cette étape ajoute deux contrôles en lecture seule :

- **scripts/preflight_k3s_storage.sh** : vérifie que le CSI est enregistré sur chacun des trois workers, que chaque nœud publie un identifiant CSI et la topologie attendue ;
- **scripts/verify_k3s_storage_runtime.sh** : après application des clusters PostgreSQL et Kafka, vérifie les PVC/PV réels, leur rattachement au pilote CSI et la politique **Retain**.

Les deux scripts exigent **PME_KUBE_CONTEXT** et appellent kubectl avec **--context**. Ils ne créent, ne suppriment et ne modifient aucune ressource. La seconde recette ne remplace ni un test de lecture/écriture applicatif, ni un exercice de panne de stockage.

## 2. Contrat attendu pour la StorageClass

La StorageClass **pme-ha-block** doit être créée par le pilote CSI choisi et satisfaire les propriétés suivantes :

| Propriété | Attendu | Pourquoi |
|---|---|---|
| provisioner | Nom exact du pilote CSI installé | Relier la classe au contrôleur CSI |
| volumeBindingMode | WaitForFirstConsumer | Attendre le placement du Pod avant de provisionner le volume |
| reclaimPolicy | Retain | Éviter la suppression automatique du disque quand un PVC est libéré |
| allowVolumeExpansion | true | Autoriser l'agrandissement des PVC lorsque le pilote le supporte |

Le pilote doit être déclaré dans l'objet **CSIDriver** et enregistré dans le **CSINode** de chacun des trois workers Ready/planifiables. Chaque enregistrement doit exposer un **nodeID** non vide et la clé de topologie utilisée pour le placement.

Par défaut, le vérificateur attend la clé Kubernetes **topology.kubernetes.io/zone**. Si le pilote du fournisseur utilise une clé distincte, confirmer son sens dans la documentation du pilote puis définir **PME_CSI_TOPOLOGY_KEY**. Cette clé doit être présente sur les trois nœuds et apparaître dans les **topologyKeys** du pilote pour chacun d'eux. Le contrôle vérifie aussi que la correspondance avec les zones Kubernetes est bijective : aucun domaine CSI ne peut regrouper plusieurs zones déclarées, et une zone Kubernetes ne peut pas être découpée en plusieurs valeurs CSI.

Ce contrôle vérifie les labels Kubernetes et la déclaration CSI ; il ne prouve pas l'indépendance physique des zones. La topologie réelle, la réplication des blocs, le comportement après perte d'une zone et les garanties de durabilité doivent être confirmés dans la documentation contractuelle du fournisseur.

## 3. Décisions fournisseur à valider avant installation

Ne pas sélectionner un CSI uniquement parce qu'il expose une StorageClass. Pour chaque candidat, vérifier :

- compatibilité explicite avec Kubernetes 1.36/K3s et les versions de noyau Linux des nœuds ;
- disponibilité du contrôleur CSI et du plugin de nœud sur les trois workers ;
- type de volume, mode d'accès, limites d'attachement et performances IOPS/débit ;
- réplication des données, domaines de panne, comportement de détachement/rattachement après perte d'un nœud ;
- chiffrement en transit et au repos, gestion des clés et extension des volumes ;
- topologie publiée par **CSINode**, cohérence des labels de zone et restrictions **allowedTopologies** ;
- coût des volumes, snapshots, IOPS provisionnées, transferts inter-zones et opérations.

Une classe de stockage bloc zonale n'est pas nécessairement répliquée entre les zones. Inversement, un stockage multi-zone partagé peut avoir un comportement différent d'un disque attaché à une seule zone. Ne pas déduire la sémantique du stockage du seul nom du pilote ou de la présence du mot « HA ».

Les snapshots CSI sont une capacité complémentaire à évaluer, pas un prérequis ajouté à cette tranche. Les sauvegardes PostgreSQL restent basées sur Barman Cloud, les backups physiques et les WAL vers un stockage objet extérieur. Les réplicas Kafka ne remplacent pas une stratégie de sauvegarde/export des événements.

## 4. Préflight après installation du pilote CSI

Sur une machine d'administration disposant de kubectl et Python 3, sélectionner explicitement le contexte approuvé :

    kubectl config get-contexts
    export PME_KUBE_CONTEXT="<nom-exact-du-contexte-k3s-ha-approuve>"
    export PME_CSI_TOPOLOGY_KEY="topology.kubernetes.io/zone"

    PME_KUBE_CONTEXT="$PME_KUBE_CONTEXT" \
    PME_CSI_TOPOLOGY_KEY="$PME_CSI_TOPOLOGY_KEY" \
      bash scripts/preflight_k3s_storage.sh

Résultat attendu : StorageClass conforme, objet CSIDriver présent, trois workers Ready/planifiables, enregistrement du même pilote dans les trois objets CSINode, nodeID non vide et topologie CSI cohérente avec les trois zones Kubernetes.

Le préflight est en lecture seule. Il ne faut pas installer CNPG, Barman ou Strimzi tant que le contrôle CSI échoue. Le pilote et la StorageClass sont des prérequis d'infrastructure à mettre en place avec la procédure officielle du fournisseur ; aucun installateur générique n'est commité ici.

## 5. Recette des volumes après déploiement de PostgreSQL et Kafka

Après installation des opérateurs, création des secrets hors Git, configuration du bucket Barman et application des deux clusters :

    PME_KUBE_CONTEXT="$PME_KUBE_CONTEXT" \
    PME_CSI_TOPOLOGY_KEY="$PME_CSI_TOPOLOGY_KEY" \
      bash scripts/verify_k3s_storage_runtime.sh

Le contrôle exige au minimum :

| Namespace | PVC attendus | Critères |
|---|---:|---|
| pme-data | 3 | PVC Bound, StorageClass pme-ha-block, PV CSI, reclaim Retain |
| pme-messaging | 6 | PVC Bound, StorageClass pme-ha-block, PV CSI, reclaim Retain |

Pour chaque claim, le vérificateur retrouve le PV nommé par **spec.volumeName**, vérifie que le pilote de **spec.csi.driver** correspond au provisionneur, que la référence **claimRef** pointe vers le PVC d'origine et que le PV conserve la politique **Retain**. Si le PV expose une affinité de nœud pour la clé de topologie sélectionnée, les valeurs doivent appartenir aux domaines CSI connus.

Le postflight est volontairement exécuté après le déploiement : avant cela, les six PVC Kafka et les trois PVC PostgreSQL n'existent pas encore. Le script ne crée aucun volume de test et ne nettoie aucun volume.

Compléter cette preuve par les contrôles d'état applicatifs des documentations PostgreSQL et Kafka : trois instances CNPG Ready, trois contrôleurs KRaft, trois brokers Ready, ISR suffisants, et vérification de l'écriture/lecture des données. Une CI verte sur le rendu YAML ne démontre pas qu'un disque a été provisionné ou monté.

## 6. Diagnostic en cas d'échec

| Symptôme | Vérification suivante |
|---|---|
| CSIDriver absent | Vérifier le déploiement du contrôleur CSI et le nom du provisionneur |
| CSINode absent sur un worker | Vérifier le DaemonSet CSI node plugin, kubelet et les événements du nœud |
| nodeID absent | Consulter les logs du plugin CSI sur le nœud concerné |
| Clé topologique absente | Vérifier la configuration NodeGetInfo et les labels de nœud du fournisseur |
| PVC Pending | Examiner les événements du PVC, le scheduler, les quotas, la capacité et les restrictions de topologie |
| PV non-CSI ou autre driver | Vérifier le provisionneur de la StorageClass et le contrôleur qui a créé le PV |
| PV avec Delete | Arrêter avant toute suppression de PVC et corriger la classe/provisionnement selon la procédure fournisseur |

Conserver les sorties suivantes, sans inclure de secret ni de kubeconfig :

    kubectl --context "$PME_KUBE_CONTEXT" get storageclass pme-ha-block -o yaml
    kubectl --context "$PME_KUBE_CONTEXT" get csidriver
    kubectl --context "$PME_KUBE_CONTEXT" get csinode -o wide
    kubectl --context "$PME_KUBE_CONTEXT" get nodes -L topology.kubernetes.io/zone
    kubectl --context "$PME_KUBE_CONTEXT" get pvc -n pme-data -o wide
    kubectl --context "$PME_KUBE_CONTEXT" get pvc -n pme-messaging -o wide
    kubectl --context "$PME_KUBE_CONTEXT" get pv

## 7. Portée des contrôles et état réel

- Les tests unitaires utilisent des réponses Kubernetes simulées ; ils valident les règles de contrôle, pas un fournisseur.
- Le job CI exécute les tests unitaires et la vérification de syntaxe des scripts sans accès à un cluster hébergé.
- Le laboratoire K3d mono-nœud n'est pas la cible et ne doit pas satisfaire le préflight CSI HA.
- Aucun pilote CSI, StorageClass fournisseur, PVC hébergé, volume bloc, bucket ou secret réel n'a été provisionné par cette PR.
- Les zones doivent encore être confirmées physiquement chez l'hébergeur et le comportement de reprise doit être testé sur la plateforme choisie.

La prochaine étape après sélection du fournisseur sera une recette contrôlée du provisioning, du montage, de l'extension et du comportement après perte d'un worker, avant d'autoriser la mise en service des données.
