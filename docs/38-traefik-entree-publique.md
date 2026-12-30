# Entrée HTTP(S) Traefik et protection des routes publiques

## 1. Objectif et périmètre

Le laboratoire K3d réutilise le contrôleur Traefik installé et géré par K3s. Il n'installe pas un second contrôleur et ne publie pas directement les Services applicatifs comme point d'entrée principal.

Le port privé `18765` est le défaut retenu après un test réel dans le Codespace de recette du 8 décembre 2026 : le tunnel sur `8443` renvoyait une 404 de la passerelle Codespaces alors que `18765` servait correctement un endpoint de test. `18765` n'est pas un port réservé ou garanti par GitHub ; `PME_EDGE_PORT` permet de choisir une autre valeur si le tunnel de cet environnement rencontre à son tour une collision ou une erreur.

Le point d'entrée applicatif K3d est le port local `18765` par défaut, transféré vers le Service Traefik du namespace `kube-system`. Il peut être remplacé explicitement avec `PME_EDGE_PORT` (valeur validée entre 1024 et 65535). Les URLs de la boutique, de l'API et du fournisseur OIDC sont portées par ce même hôte. Le port `5173` reste le port du Service frontend dans K3d, mais il sert le build React statique produit par `frontend/Dockerfile.k8s`. Le serveur Vite de développement de `frontend/Dockerfile` est réservé au workflow Compose/Vite direct ; le script K3d ne démarre aucun port-forward frontend séparé. Les autres accès de diagnostic (8000, 8081, 3000 et 9090) restent privés. Le port 5173 est conservé pour tester la pile Compose directement ; il ne fait pas partie du parcours K3d via Traefik.

**Limite importante de Codespaces :** le navigateur accède à une URL HTTPS `*.app.github.dev` et GitHub termine TLS sur son infrastructure de transfert avant de transmettre le trafic au port local. Dans le laboratoire, Traefik reçoit donc le trafic sur son entrypoint HTTP `web` et applique le routage, la limitation de débit et les en-têtes de sécurité. Le certificat présenté au navigateur est celui de Codespaces, pas un certificat provisionné par Traefik. La configuration `edge-production` décrit le chemin HTTPS direct Traefik pour un hébergement autonome ; elle nécessite un vrai nom DNS et un Secret TLS correspondant. Elle ne rend pas à elle seule toute l'application prête pour la production.


Pour le profil K3d, l'image frontend est construite avec `frontend/Dockerfile.k8s` : Vite compile l'application dans l'étape de build, puis un serveur Node minimal sert uniquement `dist/`. Le conteneur ne lance pas Vite en mode développement et ne monte aucun cache de pré-bundling. Les URL publiques de Keycloak et du frontend ainsi que la base API sont injectées via `/runtime-config.js` à chaque démarrage ; `AuthProvider` et le client API lisent cette configuration avant l'initialisation React. Cela conserve les URL exactes calculées par le bootstrap Codespaces. Compose continue d'utiliser `frontend/Dockerfile` et Vite sur le port direct 5173.

## 2. Flux du laboratoire Codespaces

```mermaid
flowchart TD
    browser["Navigateur"] -->|"HTTPS public · TLS GitHub"| codespaces["Transfert privé Codespaces · port 18765 (PME_EDGE_PORT)"]
    codespaces -->|"HTTP local · port 80"| traefik["Traefik fourni par K3s"]
    traefik -->|"/"| frontend["React · build statique K3d"]
    traefik -->|"/api · stripPrefix"| api["FastAPI"]
    traefik -->|"/realms/pme et /resources"| keycloak["Keycloak · realm pme"]
    browser -. "Ports privés de diagnostic" .-> debug["8000 · 8081 · 3000 · 9090"]
    compose["Compose uniquement"] -.-> vite["5173 · Vite direct"]
    debug -.-> admin["Console Keycloak / API diagnostic / Grafana / Prometheus"]
```

| Route publique | Service cible | Protection |
|---|---|---|
| `/` | `frontend:5173` | En-têtes HTTP de sécurité |
| `/api` | `api:8000` | `stripPrefix /api`, en-têtes et rate limit |
| `/realms/pme` | `keycloak:8080` | En-têtes ; seul le realm applicatif est routé |
| `/resources` | `keycloak:8080` | Ressources statiques nécessaires au parcours OIDC |
| `/silent-check-sso.html` | `frontend:5173` | Route exacte réservée au callback iframe ; `X-Frame-Options: SAMEORIGIN` uniquement sur ce fichier |

Il n'existe pas de route Traefik vers `/admin`, `/realms/master`, le port management Keycloak 9000, PostgreSQL, Kafka, Prometheus ou Grafana. Les URL Keycloak d'administration restent accessibles uniquement via le port 8081 privé du Codespace.

## 3. Middlewares et contrôle d'accès

Les ressources sont définies dans `deploy/k8s/overlays/edge` :

- `pme-security-headers` : `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, Referrer-Policy, Permissions-Policy et HSTS (15552000 secondes, sans `includeSubDomains` ni preload). `forceSTSHeader` est nécessaire dans le laboratoire car TLS est terminé par le proxy Codespaces en amont de Traefik.
- `pme-api-strip-prefix` : enlève uniquement le préfixe `/api` avant d'envoyer la requête à FastAPI.
- `pme-api-rate-limit` : 120 requêtes par période d'une minute, avec un burst de 60. Il s'agit d'une limite globale par adresse source telle que vue par Traefik ; derrière un proxy partagé, plusieurs utilisateurs peuvent être vus sous une adresse amont commune. La stratégie d'adresse client et les proxies de confiance devront être réglés pour chaque hébergeur avant une exposition de production.
- `pme-redirect-to-https` : utilisé uniquement par le profil auto-hébergé pour rediriger l'entrypoint `web` vers HTTPS.

Les Ingress sont scindés :
- `pme-public` porte la boutique et les chemins OIDC ;
- `pme-public-api` porte uniquement `/api` et reçoit les middlewares API.

Cette séparation évite de retirer `/api` aux URLs Keycloak ou à la boutique. Le callback `silent-check-sso.html` est publié par un Ingress distinct à chemin exact et priorité explicite : le middleware standard conserve `X-Frame-Options: DENY` pour la boutique, tandis que ce seul fichier reçoit `SAMEORIGIN`, nécessaire à l'iframe de vérification silencieuse. Sa CSP est limitée à `default-src 'none'`, au script inline du callback et à `frame-ancestors 'self'`. Aucun autre chemin frontend n'est autorisé à être intégré dans une iframe.

La configuration `KC_HOSTNAME_ADMIN` ne constitue pas un contrôle d'accès : Keycloak précise que les endpoints REST d'administration peuvent toujours répondre sur le hostname frontend si le reverse proxy les laisse passer. La restriction est donc réalisée par les règles de routage elles-mêmes : aucune route vers Keycloak n'existe pour `/admin` ni pour `/realms/master`. La console du laboratoire utilise le port 8081 privé ; dans une cible auto-hébergée, l'administration devra passer par un port-forward Kubernetes authentifié, un VPN ou un bastion privé, jamais par un Ingress public générique. Voir la [documentation Keycloak sur les hostnames et l'administration](https://www.keycloak.org/server/hostname).

La limitation Traefik n'est pas une authentification. Les routes API métier sous `/api/admin` restent protégées par la validation Bearer/OIDC et le rôle `admin` dans FastAPI. Une requête anonyme sur `/api/auth/me` et sur une route administrative doit être refusée (HTTP 401). Les vérifications de rôle pour un utilisateur connecté restent assurées par l'API ; Traefik ne remplace pas l'autorisation applicative.

## 4. HTTPS local macOS avec cert-manager

Le profil Kubernetes local sur un Mac termine TLS directement dans Traefik. Il conserve le port HTTP `18765` pour rediriger le navigateur vers `https://localhost:18443`. Le point d'entrée HTTPS est transféré vers l'entrypoint Traefik `websecure` (443) ; la boutique, l'API publique et l'issuer OIDC du realm `pme` partagent la même origine HTTPS.

Le script `scripts/k8s-demo.sh` sélectionne automatiquement cet overlay lorsque le profil est `local` et que l'environnement n'est pas Codespaces. Le déploiement :
1. télécharge le manifeste statique cert-manager `v1.22.0` depuis la release officielle et vérifie son SHA-256 avant application ;
2. crée une CA racine locale RSA 3072 dans `.local/pki` (clé privée en mode `0600`) ou réutilise la CA existante sans la faire tourner ;
3. copie la clé et le certificat de cette CA dans le Secret Kubernetes `pme-local-root-ca`, consommé par l'Issuer `pme-local-ca` ;
4. demande au Certificate `pme-local-tls` un certificat serveur ECDSA P-256 avec les SAN `localhost`, `127.0.0.1` et `::1` ;
5. attend la condition `Ready`, vérifie la chaîne, le nom DNS et les adresses IP, puis expose Traefik sur le port local HTTPS `18443`.

La release cert-manager 1.22 prend en charge Kubernetes 1.34 à 1.38 (versions testées 1.34 à 1.37), ce qui couvre le K3s 1.36 du laboratoire. Le manifeste et sa version restent épinglés pour des reconstructions reproductibles. Voir la [politique officielle de compatibilité cert-manager](https://cert-manager.io/docs/releases/) et la [procédure d'installation par manifeste statique](https://cert-manager.io/docs/installation/kubectl/).

### Faire reconnaître la CA par macOS et le navigateur

Le certificat racine généré pour `localhost` est une autorité privée au périmètre de ton poste ; il n'est pas approuvé publiquement. Une fois le premier démarrage terminé, depuis la racine du dépôt, exécuter explicitement :

```bash
bash scripts/trust-local-ca-macos.sh
```

macOS demande une autorisation administrateur pour ajouter la CA au trousseau système `/Library/Keychains/System.keychain`. Redémarrer Chrome ou Safari après l'import. Firefox peut nécessiter l'import séparé du fichier `.local/pki/pme-local-root-ca.crt` dans ses autorités. La clé privée `.local/pki/pme-local-root-ca.key` reste sur le poste, n'est jamais committée et ne doit pas être partagée.

Let's Encrypt ne délivre pas de certificat pour le nom `localhost`. La CA locale est donc le choix adapté à cette recette de développement ; elle ne rend pas les certificats reconnus sur d'autres machines. Pour un vrai domaine public, utiliser le profil `edge-production` et un certificat émis par une autorité publiquement reconnue, après configuration du DNS et des ports 80/443. Voir la [documentation Let's Encrypt sur les certificats localhost](https://letsencrypt.org/docs/certificates-for-localhost/) et la [précaution de cert-manager sur les Issuers CA](https://cert-manager.io/docs/configuration/ca/).

| URL locale | Usage | Exposition |
|---|---|---|
| `https://localhost:18443` | Boutique, API via `/api`, OIDC realm `pme` | Traefik `websecure`, certificat cert-manager |
| `http://localhost:18765` | Entrée HTTP redirigée vers HTTPS | Traefik `web` |
| `http://localhost:8081/admin/` | Console Keycloak | Port-forward privé |
| `http://localhost:8000/docs` | Documentation API directe | Port-forward privé |
| `http://localhost:3000` | Grafana | Port-forward privé |
| `http://localhost:9090` | Prometheus | Port-forward privé |

Le middleware local remet HSTS à `max-age=0` : le point d'entrée TLS utilise un port non standard (`18443`) et on évite ainsi qu'une ancienne politique HSTS ne transforme à tort les autres ports HTTP de `localhost`. Les en-têtes anti-framing, CSP du callback OIDC, rate-limit et protection des routes restent appliqués.

Ce profil CA est réservé au laboratoire local. Un Issuer CA de cert-manager stocke la clé de signature dans un Secret Kubernetes et ne constitue pas un service PKI de production : il faudrait alors concevoir la protection, la rotation, la distribution de confiance et la reprise de la CA.

## 5. Configuration HTTPS auto-hébergée

Le rendu `deploy/k8s/overlays/edge-production` est un exemple de terminaison TLS directe dans Traefik. Il réutilise les mêmes Services applicatifs du namespace `pme-demo` et suppose donc que ceux-ci existent déjà.

Avant de l'appliquer :

1. Remplacer `shop.example.invalid` dans `ingress-production.yaml` et `ingress-http-redirect.yaml` par le vrai nom DNS.
2. Obtenir un certificat valide pour ce nom DNS depuis l'autorité de certification choisie.
3. Créer le Secret TLS dans le namespace des Ingress :
   ```bash
   kubectl -n pme-demo create secret tls pme-edge-tls \
     --cert=/chemin/vers/fullchain.pem \
     --key=/chemin/vers/privkey.pem \
     --dry-run=client -o yaml | kubectl apply -f -
   ```
4. Vérifier le DNS, le firewall et l'exposition des ports 80/443 du nœud Traefik.
5. Rendre disponibles les services de l'application avec une configuration compatible production avant d'activer ce profil. Le frontend du laboratoire est servi depuis un build React statique, mais Keycloak utilise toujours `start-dev` et les services stateful restent mono-réplique ; ce manifeste ne doit pas être interprété comme une certification de production.
6. Appliquer le profil edge après validation :
   ```bash
   kubectl apply -k deploy/k8s/overlays/edge-production
   kubectl -n pme-demo get ingress
   kubectl -n pme-demo describe ingress pme-public
   ```

Les routes HTTPS utilisent l'entrypoint Traefik `websecure` et le Secret `pme-edge-tls`. L'Ingress `pme-http-to-https` écoute sur `web` et applique `redirectScheme`. Les clés privées et certificats ne doivent jamais être commités.

## 6. Vérifications automatiques

La validation est intégrée à `scripts/validate_kustomize.sh` :

- rendu Kustomize des profils local, local HTTPS et edge auto-hébergé ;
- validation Kubeconform des ressources Kubernetes natives ;
- contrôle Python dédié des ressources Middleware, des routes, des services cibles, des middlewares appliqués, du TLS et de la redirection ;
- compilation des scripts de contrôle.

Le démarrage du laboratoire exécute une recette via Traefik :
- sur le Mac, le profil local vérifie le certificat cert-manager (chaîne et SAN), la route HTTPS, l'issuer OIDC en HTTPS et la redirection HTTP vers le port 18443 ;
- dans Codespaces et le profil multi-nœuds, le chemin HTTP local continue d'être testé sous la terminaison TLS GitHub ou par la recette K3d existante ;
- disponibilité de `/silent-check-sso.html` avec le middleware same-origin dédié ;
- disponibilité de la boutique et de la découverte OIDC ;
- issuer OIDC attendu ;
- présence des en-têtes de sécurité ;
- HTTP 401 sur les routes API protégées sans jeton ;
- vérification que `/admin/realms/master` ne rejoint pas la console Keycloak depuis le point d'entrée public.

La CI K3d exécute cette recette dans un cluster temporaire. Elle ne remplace pas la vérification visuelle de l'URL HTTPS privée du Codespace réel.

## 7. Commandes de diagnostic

Depuis la racine du dépôt :

```bash
# Profil local Mac : certificat, Issuer et Certificate
.local/bin/kubectl --context k3d-pme-local -n pme-demo get issuer,certificate
openssl verify -CAfile .local/pki/pme-local-root-ca.crt <(   .local/bin/kubectl --context k3d-pme-local -n pme-demo get secret pme-local-tls \
    -o jsonpath='{.data.tls\.crt}' | base64 -D)

# Découverte OIDC HTTPS et redirection HTTP
curl --cacert .local/pki/pme-local-root-ca.crt https://localhost:18443/realms/pme/.well-known/openid-configuration
curl -sSI http://localhost:18765/

# Refus attendu sans Bearer
curl --cacert .local/pki/pme-local-root-ca.crt -i https://localhost:18443/api/auth/me
curl --cacert .local/pki/pme-local-root-ca.crt -i 'https://localhost:18443/api/admin/products?limit=100'

# Middlewares, routes et journaux Traefik
.local/bin/kubectl --context k3d-pme-local -n pme-demo get ingress,middleware
.local/bin/kubectl --context k3d-pme-local -n kube-system logs deploy/traefik --tail=100
```

Pour arrêter les port-forwards et mettre le cluster K3d en pause sans supprimer ses données :

```bash
bash scripts/k8s-demo.sh stop
```

Ne pas rendre les ports de diagnostic publics pour contourner l'Ingress. Les URLs 5173, 8000 et 8081 doivent rester privées dans Codespaces.
