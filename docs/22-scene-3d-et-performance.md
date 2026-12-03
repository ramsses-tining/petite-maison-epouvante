# Scène 3D immersive et budget de performance

## Objectif visuel

L'accueil de La Petite Maison de l'Épouvante présente un cabinet de curiosités nocturne : une porte ancienne entrouverte, un encadrement en bois sombre, des livres, une lueur chaude, un cristal et des poussières lumineuses.

La scène complète le texte d'accueil sans masquer le bouton d'accès au catalogue. Elle reste volontairement limitée à la zone Hero : les écrans du catalogue, du panier, des commandes et de l'administration ne dépendent pas de WebGL.

## Implémentation

- Three.js `0.187.0`, version exacte déclarée dans `frontend/package.json`.
- Import dynamique depuis `CuriosityScene.jsx` après le montage React.
- Géométrie procédurale : aucun modèle 3D externe, CDN, image distante ou service tiers n'est requis.
- Matériaux PBR simples, éclairage limité, sans ombres temps réel ni post-traitement.
- Densité des particules plafonnée à 78 sur grand écran et 34 sur petit écran.
- Ratio de pixels limité à 1.5 sur grand écran et 1 sur petit écran.
- Rendu WebGL 2 avec `powerPreference: low-power` et détection de performance graphique défavorable.
- Les géométries, matériaux, écouteurs et animations sont libérés au démontage du composant.

Three.js `WebGLRenderer` requiert WebGL 2 dans la version actuelle. Lorsque le contexte ne peut pas être créé, que le navigateur ne dispose pas de WebGL 2 ou que le GPU est jugé trop limité, l'illustration locale `/images/hero-night.svg` reste visible.

## Mouvement et accessibilité

- Sur ordinateur, une parallaxe discrète suit le pointeur et quelques éléments bougent lentement.
- Sur petit écran, la scène est rendue une seule fois : aucune boucle d'animation n'est démarrée.
- Avec `prefers-reduced-motion: reduce`, la scène est également rendue une seule fois, sans mouvement continu.
- La scène est décorative pour les technologies d'assistance ; son conteneur expose une description textuelle unique.
- Le texte, les liens et les contrôles restent des éléments HTML classiques et accessibles au clavier.
- Le geste de pointeur n'est pas nécessaire pour atteindre le catalogue ou utiliser le site.

## Vérification

Depuis la racine du dépôt :

```bash
docker compose build frontend
docker compose up -d frontend
docker compose logs --tail=80 frontend
```

Le build Vite vérifie la résolution du module Three.js et produit un chunk chargé dynamiquement. Sur navigateur, contrôler :
1. l'affichage du cabinet 3D sur un ordinateur compatible WebGL 2 ;
2. le repli sur l'illustration lorsque WebGL est désactivé ;
3. l'absence de mouvement continu avec la préférence de réduction des animations ;
4. l'affichage du texte et du bouton « Explorer la boutique » sur petit écran ;
5. le bon fonctionnement du catalogue, du panier et de Keycloak indépendamment de la scène.

La CI compile la boutique dans le smoke test Compose. La vérification visuelle sur des GPU et navigateurs physiques reste une recette manuelle ; un build réussi ne prouve pas que tous les appareils disposent d'un contexte WebGL 2.

## Limites assumées

## Présentation 3D des produits

Les fiches produit disposent d'un second niveau 3D, chargé à la demande lorsque le visiteur ouvre une fiche dans le catalogue.

- Le composant `ProductArtifactScene.jsx` utilise le même Three.js `0.187.0`.
- Une couverture est dessinée dans un Canvas local à partir du nom et du SKU réel du produit.
- Le livre est construit avec des géométries locales : couverture, pages, tranche, ornements métalliques et socle.
- Aucune image, police, texture ou modèle distant n'est téléchargé.
- Le module est chargé avec `React.lazy` et Three.js via un import dynamique. Aucun contexte WebGL produit n'est créé tant qu'une fiche n'est pas ouverte.
- L'illustration SVG déjà disponible reste visible pendant le chargement et en cas d'échec WebGL.
- Sur mobile, ou avec `prefers-reduced-motion`, le modèle est rendu une fois sans animation continue.
- Le ratio de pixels et le nombre de particules sont limités ; les ressources sont libérées à la fermeture de la fiche.

Les cartes du catalogue reçoivent également une perspective CSS discrète uniquement avec un dispositif de pointage compatible et lorsque l'utilisateur n'a pas demandé la réduction des animations. Le parcours au clavier reste disponible avec les boutons HTML existants.

## Limites assumées

Cette étape présente les articles comme des livres de collection, ce qui correspond aux produits de démonstration actuels. Les futures catégories de produits (figurines, objets, textiles, etc.) demanderont des modèles 3D dédiés. La scène d'accueil reste un décor procédural, pas une visite interactive complète du bâtiment. La compatibilité GPU réelle doit toujours être validée manuellement sur Codespaces et sur un appareil mobile.
