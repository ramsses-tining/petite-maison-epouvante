# Démonstration mTLS entre FastAPI et PostgreSQL

## 1. Objectif et périmètre

Le projet fonctionne normalement avec Docker Compose, sans PKI interne ni mTLS obligatoire. Ce laboratoire ajoute une variante facultative pour démontrer et tester l'authentification mutuelle TLS sur un flux interne précis : **FastAPI vers PostgreSQL**.

Le profil ne change pas le démarrage habituel, ne chiffre pas le parcours navigateur et ne transforme pas la configuration Codespaces en environnement de production.

## 2. Architecture du laboratoire

~~~mermaid
flowchart LR
    api["FastAPI<br/>Certificat client pme_app"] <-->|"TLS 1.2 / 1.3<br/>mTLS + vérification du nom db"| pg[("PostgreSQL<br/>Certificat serveur DNS: db")]
    ca["CA locale de développement"] -->|"Émet le certificat serveur"| pg
    ca -->|"Émet le certificat client"| api
    user["Navigateur"] -->|"HTTPS Codespaces géré par GitHub"| front["React / Vite"]
    front -->|"HTTP réseau privé Compose"| api
~~~

Le certificat serveur PostgreSQL contient le SAN DNS db, correspondant au nom utilisé par l'API dans le réseau Compose. L'API utilise sslmode=verify-full, vérifie la CA et le nom du serveur, puis présente son propre certificat client. PostgreSQL exige un certificat signé par cette CA et vérifie que son CN correspond au rôle pme_app.

La clé privée de la CA n'est jamais montée dans les conteneurs. Les certificats et clés de service sont copiés dans des volumes dédiés avec des propriétaires et permissions adaptés à chaque conteneur.

## 3. Fichiers concernés

- compose.mtls.yaml : surcharge Compose facultative, sans effet sur la configuration normale.
- infra/postgres/pg_hba.mtls.conf : refuse les connexions TCP sans TLS et les certificats clients absents ou non approuvés.
- scripts/generate-mtls-certs.sh : crée la CA locale et les certificats serveur/client.
- scripts/dev-up-mtls.sh : lance la pile avec la surcharge mTLS.
- scripts/test-postgres-mtls.sh : vérifie le chiffrement et les refus attendus.
- backend/app/core/config.py : ajoute les paramètres TLS PostgreSQL facultatifs.

Les certificats sont générés dans .local/mtls/, répertoire ignoré par Git. Ne copie jamais les clés privées dans le dépôt, une issue, une capture d'écran ou une image de conteneur.

## 4. Démarrer le profil mTLS dans Codespaces

Depuis la racine du dépôt :

~~~bash
git status --short --branch
git switch develop
git pull --ff-only origin develop
bash scripts/dev-up-mtls.sh
~~~

Le script génère les certificats locaux, crée les secrets applicatifs manquants si nécessaire, démarre Keycloak, PostgreSQL, l'API et le frontend, puis applique les migrations et le seed idempotent.

Ce profil désactive temporairement le profil observability. Le service postgres_exporter ne possède pas encore de certificat client propre ; il ne doit donc pas être lancé contre le PostgreSQL qui exige mTLS. Le démarrage habituel avec bash scripts/dev-up.sh conserve la supervision.

## 5. Contrôler le mTLS

Après le démarrage :

~~~bash
bash scripts/test-postgres-mtls.sh
docker compose -f compose.yaml -f compose.mtls.yaml ps
~~~

Le test valide trois résultats :

1. La session réelle de l'API apparaît comme chiffrée dans pg_stat_ssl, avec TLS 1.2 ou 1.3.
2. Une connexion avec TLS mais sans certificat client est refusée.
3. Une connexion sans TLS est refusée.

Un test positif seul ne suffit pas : les deux essais négatifs sont nécessaires pour démontrer que PostgreSQL exige bien le certificat client.

## 6. Revenir au démarrage classique

Le profil mTLS réutilise les volumes de données PostgreSQL et Keycloak. Pour arrêter la variante mTLS sans supprimer les données :

~~~bash
docker compose -f compose.yaml -f compose.mtls.yaml down --remove-orphans
bash scripts/dev-up.sh
~~~

Ne rajoute pas --volumes ou -v à la commande down : les volumes contiennent les données locales de la boutique.

Le dossier .local/mtls/ peut être conservé pour les prochains démarrages du profil. Pour réinitialiser cette CA de développement, arrête les conteneurs qui l'utilisent puis supprime uniquement ce dossier local. Cette opération invalide tous les certificats émis par cette CA.

## 7. Limites et exigences avant production

Ce laboratoire est un support de démonstration et de validation, pas une PKI d'entreprise :

- la CA est locale, auto-générée et non sauvegardée ;
- il n'existe pas encore de mécanisme de révocation ni de rotation automatisée ;
- le certificat client est dédié à l'identité PostgreSQL pme_app ;
- postgres_exporter est laissé hors du profil tant qu'il ne dispose pas de son propre certificat client ;
- les échanges API vers Keycloak restent distincts et ne sont pas couverts par ce mTLS ;
- le navigateur utilise toujours HTTPS public Codespaces, sans certificat client individuel ;
- l'environnement de développement conserve Keycloak start-dev, H2 et Vite ; il n'est pas prêt pour une exposition en production.

Pour un hébergement réel, il faudra choisir une cible, séparer les réseaux Compose, protéger les secrets avec le mécanisme de l'hébergeur, prévoir le renouvellement et la révocation des certificats, puis tester une restauration. Une CA de production et sa clé de signature ne doivent jamais être stockées dans Git ni dans une image de conteneur.
