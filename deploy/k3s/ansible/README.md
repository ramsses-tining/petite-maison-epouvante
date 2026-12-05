# Bootstrap K3s HA avec Ansible

**Statut :** première automatisation de bootstrap ; elle ne déploie pas encore PostgreSQL/CloudNativePG, Kafka/Strimzi, Keycloak production, l'Ingress, les applications ou la supervision du futur cluster.

Cette procédure installe un cluster K3s avec etcd embarqué : exactement trois serveurs K3s, puis au moins trois agents. Elle est destinée à être exécutée depuis une machine d'administration disposant d'Ansible et d'un accès SSH aux hôtes Linux. Elle n'utilise pas le Codespace et ne crée aucune VM, aucun bucket ni aucune ressource cloud.

## 1. Architecture attendue avant exécution

| Rôle | Nombre | Exigence |
|---|---:|---|
| Serveur bootstrap | 1 | Initialise le datastore etcd |
| Serveurs supplémentaires | 2 | Rejoignent le cluster existant ; pas de second `cluster-init` |
| Agents/Workers | 3 minimum | Reçoivent les workloads applicatifs et data |
| Domaines de panne | 3 minimum | Serveurs et workers répartis entre trois zones/hôtes indépendants |
| Point d'entrée API | 1 | DNS/VIP/load balancer stable sur TCP 6443 |

Les trois serveurs etcd doivent être répartis sur trois domaines de panne réels. Trois VM sur un seul hôte physique ou dans la même zone ne démontrent pas une HA contre la perte de cet hôte/zone.

Le DNS/VIP du point d'entrée doit déjà router le port TCP 6443 vers le premier serveur lors du bootstrap, puis vers les trois serveurs après leur intégration. Le playbook ajoute ce nom dans le SAN TLS K3s. Il ne crée ni load balancer ni DNS.

Le bootstrap démarre K3s sur le premier serveur sans token préexistant. Il récupère ensuite le token serveur généré par K3s en mémoire Ansible, sans le journaliser, et le transmet aux serveurs suivants et aux agents. Le secret n'est jamais écrit dans le dépôt.

## 2. Réseau à préparer chez l'hébergeur

Les règles doivent être appliquées dans le firewall fournisseur et, si nécessaire, sur les hôtes. Le playbook ne modifie pas les firewalls et ne rend aucun port public.

| Source → destination | Protocole/port | Usage |
|---|---|---|
| Administrateur / workers → API stable | TCP 6443 | Kubernetes API et jonction des nœuds |
| Serveurs K3s ↔ serveurs K3s uniquement | TCP 2379-2380 | Quorum etcd embarqué |
| Tous les nœuds ↔ tous les nœuds | UDP 8472 | Flannel VXLAN par défaut |
| Serveurs ↔ agents selon les opérations Kubernetes | TCP 10250 | Kubelet / métriques et opérations internes |
| Serveurs K3s → stockage objet | TCP 443 | Snapshots etcd S3-compatible |

Les ports etcd 2379-2380, Flannel 8472 et kubelet 10250 restent privés au réseau des nœuds ; ne pas les exposer à Internet. Ne pas publier PostgreSQL, Kafka, etcd, l'API interne des opérateurs, Prometheus ou Grafana. Le trafic d'entrée web HTTPS 443 sera traité dans un lot Ingress distinct.

## 3. Préparer les fichiers de configuration

Sur la machine d'administration, installer Ansible Core 2.20.x et Ansible Lint 26.11.x, puis :

```bash
cd deploy/k3s/ansible
cp inventory.example.ini inventory.ini
cp group_vars/all/vault.yml.example group_vars/all/vault.yml
```

Modifier `inventory.ini` :
- remplacer chaque IP de documentation par l'adresse privée réelle ;
- conserver exactement un hôte dans `[k3s_bootstrap]` et deux dans `[k3s_server_joiners]` ;
- déclarer au moins trois hôtes dans `[k3s_agents]` ;
- renseigner `pme_failure_domain` pour chaque hôte avec les vraies zones/hôtes physiques ;
- adapter `ansible_user` et la configuration SSH. Utiliser une clé SSH, pas un mot de passe stocké dans l'inventaire.

Modifier `group_vars/all/main.yml` :
- remplacer `k3s_api_endpoint` par le FQDN ou VIP réellement configuré ;
- conserver le port API 6443 ;
- changer la version uniquement après vérification de compatibilité et test du chemin d'upgrade.

Modifier le fichier de secrets puis le chiffrer avant toute exécution :

```bash
ansible-vault encrypt group_vars/all/vault.yml
ansible-vault edit group_vars/all/vault.yml
```

Renseigner les cinq variables S3 dans le fichier chiffré. L'endpoint est le nom d'hôte fourni par le stockage objet, sans schéma `https://`. Le bucket doit être privé, dédié aux snapshots et accessible en TLS. Le playbook conserve la vérification TLS ; ne pas activer les options de contournement du certificat.

Le bucket, la région, les identifiants, la rétention et le budget de stockage doivent être validés avant exécution. Le rôle IAM/clé d'accès doit être limité au bucket et au préfixe prévus. Ne jamais committer `inventory.ini`, `vault.yml`, les clés SSH ni les kubeconfigs.

## 4. Préparer les machines

Chaque nœud doit :
- exécuter Linux avec systemd sur x86_64 ou aarch64 ;
- avoir un nom d'hôte stable et une résolution DNS cohérente ;
- être accessible en SSH depuis la machine d'administration avec privilèges sudo ;
- disposer de curl et des prérequis de l'installateur K3s ;
- avoir horloge synchronisée, stockage SSD adapté et ressources dimensionnées ;
- joindre le FQDN/VIP de l'API et le stockage objet ;
- respecter les règles réseau de la section 2.

L'adresse API doit être opérationnelle avant le playbook. Pour l'étape bootstrap, le VIP/load balancer doit pointer vers le premier serveur. Après ajout des deux autres serveurs, il doit distribuer TCP 6443 sur les trois serveurs sains.

## 5. Contrôles effectués par le playbook

Avant toute connexion aux nœuds, le préflight vérifie :
- exactement trois serveurs K3s (un bootstrap et deux serveurs joignants) ;
- trois agents minimum ;
- trois domaines de panne distincts pour les serveurs et leur couverture par les agents ;
- un endpoint API réel, pas le domaine de documentation ;
- les variables du stockage S3 dans le fichier Vault, sans valeurs d'exemple.

Le playbook vérifie ensuite Linux/systemd/architecture, installe une version K3s épinglée, active le chiffrement des Secrets Kubernetes au repos sur les trois serveurs, crée les snapshots etcd toutes les six heures et configure leur transfert S3 avec une rétention. Les fichiers de configuration qui contiennent token/credentials sont root-only (0600). Le playbook attend que tous les nœuds soient Ready, vérifie leur nombre puis demande un snapshot initial.

Le token serveur généré par K3s est un secret racine : il permet de rejoindre le cluster et protège des données confidentielles du datastore. Après le bootstrap, sauvegarder séparément `/var/lib/rancher/k3s/server/token` dans un gestionnaire de secrets ou un fichier Ansible Vault chiffré et protégé hors du cluster. Ne pas le stocker dans le bucket etcd, dans Git, dans un artefact CI ou dans un ticket. La sauvegarde du snapshot etcd sans ce token ne constitue pas un PRA complet.

## 6. Exécuter depuis la machine d'administration

À partir du dossier `deploy/k3s/ansible`, après validation du fournisseur, des machines, du réseau, du DNS/VIP, du stockage et du budget :

```bash
ansible-playbook -i inventory.ini site.yml --ask-vault-pass
```

Le playbook modifie les hôtes ciblés : il installe K3s, active les services et configure le stockage objet pour les snapshots. Ne pas l'exécuter sur un cluster existant sans procédure de migration et sauvegarde préalable. Il n'est pas conçu pour convertir le laboratoire K3d mono-nœud existant en cluster HA.

## 7. Après le bootstrap : preuves et validations restantes

Le succès de ce playbook démontre le bootstrap et l'enregistrement des nœuds, pas toute la haute disponibilité. Après exécution, conserver dans un dossier d'exploitation protégé :
- la version K3s de chaque serveur/agent ;
- `kubectl get nodes -o wide` et les labels de zones ;
- `kubectl get --raw='/readyz?verbose'` ;
- la liste du snapshot initial et sa présence dans le bucket S3 ;
- l'état du chiffrement des Secrets via `k3s secrets-encrypt status` ;
- la preuve que les ports etcd/kubelet/Flannel ne sont pas publiquement accessibles ;
- le token serveur sauvegardé séparément, sans le joindre aux preuves.

Les tests de panne (perte serveur etcd, perte worker), tests de restauration etcd avec le token, CloudNativePG failover/PITR, Strimzi KRaft, réplication Kafka, TLS/ACL, NetworkPolicies, ingress et déploiement applicatif sont des étapes suivantes. Aucune de ces validations n'est considérée comme faite par la seule réussite du bootstrap.

## 8. Références officielles

- K3s — [HA avec embedded etcd](https://docs.k3s.io/installation/ha-embedded)
- K3s — [Configuration du serveur](https://docs.k3s.io/installation/configuration)
- K3s — [Sauvegarde et restauration](https://docs.k3s.io/datastore/backup-restore)
- K3s — [Options de snapshots etcd](https://docs.k3s.io/cli/etcd-snapshot)
- K3s — [Chiffrement des Secrets au repos](https://docs.k3s.io/security/secrets-encryption)
