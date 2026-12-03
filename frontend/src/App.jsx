import { useEffect, useMemo, useState } from "react";

import { getProtectedJson, getPublicJson } from "./api/client.js";
import { useAuth } from "./auth/AuthProvider.jsx";

const PRODUCT_ART = {
  "PME-DEMO-001": "/images/grimoire.svg",
  "PME-DEMO-002": "/images/corbeaux.svg",
  "PME-DEMO-003": "/images/archives.svg",
};

function formatPrice(product) {
  const amount = Number(product.price);
  if (!Number.isFinite(amount)) return "Prix non disponible";

  return new Intl.NumberFormat("fr-FR", {
    style: "currency",
    currency: product.currency || "EUR",
  }).format(amount);
}

function Header({ auth, profile, onLogin, onLogout }) {
  return (
    <header className="site-header">
      <a className="brand" href="#accueil" aria-label="Retour à l'accueil">
        <span className="brand-mark" aria-hidden="true">✦</span>
        <span className="brand-name">
          <strong>La Petite Maison</strong>
          <small>de l'Épouvante</small>
        </span>
      </a>

      <nav className="main-nav" aria-label="Navigation principale">
        <a href="#catalogue">La boutique</a>
        <a href="#maison">La maison</a>
      </nav>

      <div className="header-account">
        {!auth.ready ? (
          <span className="session-hint">Connexion…</span>
        ) : auth.authenticated ? (
          <>
            <span className="account-name">
              <span className="account-dot" />
              {profile?.username || auth.username || "Membre"}
            </span>
            <button className="button button-outline button-small" onClick={onLogout}>
              Déconnexion
            </button>
          </>
        ) : (
          <button className="button button-light button-small" onClick={onLogin}>
            Se connecter <span aria-hidden="true">↗</span>
          </button>
        )}
      </div>
    </header>
  );
}

function Hero() {
  return (
    <section className="hero" id="accueil">
      <div className="hero-copy">
        <p className="eyebrow"><span /> Cabinet de curiosités · Depuis la nuit des temps</p>
        <h1>Les histoires<br />ne meurent <em>jamais.</em></h1>
        <p className="hero-description">
          Livres, récits et objets singuliers pour celles et ceux qui aiment
          regarder derrière la porte… même lorsqu'elle grince.
        </p>
        <a className="button button-red" href="#catalogue">
          Explorer la boutique <span aria-hidden="true">→</span>
        </a>
        <div className="hero-note">
          <span className="note-line" />
          <span>Des découvertes à chaque page.</span>
        </div>
      </div>
      <div className="hero-art">
        <img src="/images/hero-night.svg" alt="" />
        <div className="hero-stamp">
          <span>ÉDITION</span>
          <strong>NOCTURNE</strong>
          <small>VOL. 01 — 2026</small>
        </div>
      </div>
      <div className="hero-index" aria-hidden="true">01 / 03</div>
    </section>
  );
}

function StockStatus({ stock, loading }) {
  if (loading) {
    return <span className="stock-status stock-pending">Vérification du stock…</span>;
  }
  if (!stock) {
    return <span className="stock-status stock-unknown">Stock non consultable</span>;
  }
  if (stock.available) {
    return (
      <span className="stock-status stock-available">
        <span className="status-dot" />
        Disponible · {stock.quantity} exemplaire{stock.quantity > 1 ? "s" : ""}
      </span>
    );
  }
  return (
    <span className="stock-status stock-unavailable">
      <span className="status-dot" /> Épuisé dans ce magasin
    </span>
  );
}

function ProductCard({ product, stock, stockLoading, onOpen }) {
  const image = PRODUCT_ART[product.sku] || "/images/archives.svg";

  return (
    <article className="product-card">
      <button
        className="product-art-button"
        onClick={() => onOpen(product)}
        aria-label={"Découvrir " + product.name}
      >
        <img
          className="product-art"
          src={image}
          alt={"Illustration de " + product.name}
          loading="lazy"
        />
        <span className="art-corner" aria-hidden="true">↗</span>
      </button>

      <div className="product-info">
        <p className="product-sku">{product.sku}</p>
        <h3>{product.name}</h3>
        <p className="product-description">
          {product.description || "Une curiosité à découvrir."}
        </p>
        <div className="product-bottom">
          <strong className="product-price">{formatPrice(product)}</strong>
          <StockStatus stock={stock} loading={stockLoading} />
        </div>
        <button className="text-link" onClick={() => onOpen(product)}>
          Voir la fiche <span aria-hidden="true">→</span>
        </button>
      </div>
    </article>
  );
}

function ProductDialog({ product, stock, store, onClose }) {
  if (!product) return null;
  const image = PRODUCT_ART[product.sku] || "/images/archives.svg";

  return (
    <div
      className="dialog-backdrop"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <section
        className="product-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="product-dialog-title"
      >
        <button className="dialog-close" onClick={onClose} aria-label="Fermer la fiche">×</button>
        <img src={image} alt={"Illustration de " + product.name} />
        <div className="dialog-copy">
          <p className="product-sku">{product.sku}</p>
          <h2 id="product-dialog-title">{product.name}</h2>
          <p>{product.description || "Une curiosité à découvrir."}</p>
          <strong className="dialog-price">{formatPrice(product)}</strong>
          <div className="dialog-stock">
            <span className="detail-label">Disponibilité de démonstration</span>
            <StockStatus stock={stock} loading={!stock} />
            {store && <small>{store.name} · {store.city}</small>}
          </div>
          <p className="dialog-footnote">
            Les stocks affichés proviennent des données fictives du prototype.
          </p>
        </div>
      </section>
    </div>
  );
}

export default function App() {
  const auth = useAuth();
  const [products, setProducts] = useState([]);
  const [stores, setStores] = useState([]);
  const [selectedStoreId, setSelectedStoreId] = useState("");
  const [availability, setAvailability] = useState({});
  const [catalogueLoading, setCatalogueLoading] = useState(true);
  const [stockLoading, setStockLoading] = useState(false);
  const [catalogueError, setCatalogueError] = useState("");
  const [search, setSearch] = useState("");
  const [selectedProduct, setSelectedProduct] = useState(null);
  const [profile, setProfile] = useState(null);
  const [profileError, setProfileError] = useState("");
  const [actionError, setActionError] = useState("");

  useEffect(() => {
    let active = true;

    Promise.all([
      getPublicJson("/products?limit=100"),
      getPublicJson("/stores?limit=100"),
    ])
      .then(([productRows, storeRows]) => {
        if (!active) return;
        setProducts(productRows);
        setStores(storeRows);
        setSelectedStoreId(storeRows[0]?.id || "");
        setCatalogueError("");
      })
      .catch((error) => {
        if (active) setCatalogueError(error.message || "Le catalogue est indisponible.");
      })
      .finally(() => {
        if (active) setCatalogueLoading(false);
      });

    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!selectedStoreId || products.length === 0) {
      setAvailability({});
      return undefined;
    }

    let active = true;
    setStockLoading(true);

    Promise.all(products.map(async (product) => {
      try {
        const stock = await getPublicJson(
          "/stores/" + selectedStoreId + "/products/" + product.id + "/availability",
        );
        return [product.id, stock];
      } catch {
        return [product.id, null];
      }
    }))
      .then((entries) => {
        if (active) setAvailability(Object.fromEntries(entries));
      })
      .finally(() => {
        if (active) setStockLoading(false);
      });

    return () => {
      active = false;
    };
  }, [products, selectedStoreId]);

  useEffect(() => {
    if (!auth.ready || !auth.authenticated) {
      setProfile(null);
      setProfileError("");
      return undefined;
    }

    let active = true;

    async function loadProfile() {
      try {
        const token = await auth.getAccessToken();
        if (!token) throw new Error("Le jeton de session n'est plus disponible.");

        const currentUser = await getProtectedJson("/auth/me", token);
        if (active) {
          setProfile(currentUser);
          setProfileError("");
        }
      } catch (error) {
        if (active) {
          setProfile(null);
          setProfileError(error.message || "Le profil n'a pas pu être vérifié.");
        }
      }
    }

    loadProfile();
    return () => {
      active = false;
    };
  }, [auth.ready, auth.authenticated, auth.getAccessToken]);

  const selectedStore = stores.find((store) => store.id === selectedStoreId) || null;

  const filteredProducts = useMemo(() => {
    const term = search.trim().toLocaleLowerCase("fr-FR");
    if (!term) return products;

    return products.filter((product) =>
      [product.name, product.description, product.sku]
        .filter(Boolean)
        .some((value) => value.toLocaleLowerCase("fr-FR").includes(term)),
    );
  }, [products, search]);

  async function handleLogin() {
    setActionError("");
    try {
      await auth.login();
    } catch {
      setActionError("La connexion Keycloak n'a pas pu être lancée.");
    }
  }

  async function handleLogout() {
    setActionError("");
    try {
      await auth.logout();
    } catch {
      setActionError("La déconnexion n'a pas pu être terminée.");
    }
  }

  return (
    <>
      <Header auth={auth} profile={profile} onLogin={handleLogin} onLogout={handleLogout} />
      <main>
        <Hero />

        <section className="intro-strip" id="maison">
          <p>Un peu de mystère, beaucoup d'histoires.</p>
          <span>Livres · Illustrations · Curiosités</span>
        </section>

        <section className="catalogue-section" id="catalogue">
          <div className="section-heading">
            <div>
              <p className="eyebrow"><span /> Le cabinet de curiosités</p>
              <h2>À découvrir <em>ce soir.</em></h2>
              <p className="section-description">
                Une première sélection pour ouvrir les portes de notre univers.
              </p>
            </div>
            <div className="catalogue-count">
              <strong>{String(products.length).padStart(2, "0")}</strong>
              <span>objets<br />à découvrir</span>
            </div>
          </div>

          <div className="catalogue-tools">
            <label className="search-field">
              <span className="sr-only">Rechercher un produit</span>
              <span aria-hidden="true">⌕</span>
              <input
                type="search"
                placeholder="Rechercher un titre, un récit…"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
              />
            </label>

            <label className="store-picker">
              <span>Votre boutique</span>
              <select
                value={selectedStoreId}
                onChange={(event) => setSelectedStoreId(event.target.value)}
                disabled={stores.length === 0}
              >
                {stores.map((store) => (
                  <option value={store.id} key={store.id}>
                    {store.name} — {store.city}
                  </option>
                ))}
              </select>
            </label>
          </div>

          {selectedStore && (
            <p className="stock-caption">
              Disponibilités de démonstration pour <strong>{selectedStore.name}</strong>.
            </p>
          )}

          {catalogueLoading ? (
            <div className="empty-state">Ouverture du cabinet…</div>
          ) : catalogueError ? (
            <div className="error-state" role="alert">
              <strong>Le catalogue est momentanément inaccessible.</strong>
              <span>{catalogueError}</span>
              <button className="text-link" onClick={() => window.location.reload()}>
                Réessayer →
              </button>
            </div>
          ) : filteredProducts.length === 0 ? (
            <div className="empty-state">Aucun ouvrage ne correspond à cette recherche.</div>
          ) : (
            <div className="product-grid">
              {filteredProducts.map((product) => (
                <ProductCard
                  key={product.id}
                  product={product}
                  stock={availability[product.id]}
                  stockLoading={stockLoading}
                  onOpen={setSelectedProduct}
                />
              ))}
            </div>
          )}
        </section>

        <section className="account-panel">
          <div className="account-symbol" aria-hidden="true">✧</div>
          <div>
            <p className="eyebrow">Votre espace</p>
            <h2>Les portes sont ouvertes<br />aux <em>curieux.</em></h2>
            <p>
              Connecte-toi avec ton compte pour vérifier ton identité auprès de la
              maison. Les prochains espaces client et commandes arriveront dans
              les prochaines étapes du projet.
            </p>

            {auth.authenticated && profile ? (
              <div className="profile-summary" role="status">
                <strong>Bienvenue, {profile.username || "membre"}.</strong>
                <span>Rôle(s) : {(profile.roles || []).join(", ") || "aucun rôle"}</span>
              </div>
            ) : !auth.authenticated ? (
              <button className="button button-light" onClick={handleLogin}>
                Se connecter avec Keycloak <span aria-hidden="true">↗</span>
              </button>
            ) : (
              <span className="session-hint">Vérification de la session…</span>
            )}

            {profileError && <p className="inline-error" role="alert">{profileError}</p>}
            {auth.error && <p className="inline-error" role="status">{auth.error}</p>}
            {actionError && <p className="inline-error" role="alert">{actionError}</p>}
          </div>
          <span className="account-watermark" aria-hidden="true">PME</span>
        </section>
      </main>

      <footer className="site-footer">
        <a className="brand brand-footer" href="#accueil">
          <span className="brand-mark" aria-hidden="true">✦</span>
          <span className="brand-name">
            <strong>La Petite Maison</strong>
            <small>de l'Épouvante</small>
          </span>
        </a>
        <p>Prototype de boutique — Catalogue et stocks fictifs, aucun paiement réel.</p>
        <a href="#accueil" className="back-top">Retour en haut ↑</a>
      </footer>

      <ProductDialog
        product={selectedProduct}
        stock={selectedProduct ? availability[selectedProduct.id] : null}
        store={selectedStore}
        onClose={() => setSelectedProduct(null)}
      />
    </>
  );
}
