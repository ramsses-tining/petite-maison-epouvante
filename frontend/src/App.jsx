import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import AdminPanel from "./components/AdminPanel.jsx";

import {
  addProductToCart,
  buildOrderPayload,
  calculateCartTotal,
  getCartCount,
  removeCartItem,
  updateCartItemQuantity,
} from "./cart.js";
import { getProtectedJson, getPublicJson, postProtectedJson } from "./api/client.js";
import { useAuth } from "./auth/AuthProvider.jsx";
import CuriosityScene from "./components/CuriosityScene.jsx";

const ProductArtifactScene = lazy(() => import("./components/ProductArtifactScene.jsx"));

const PRODUCT_ART = {
  "PME-DEMO-001": "/images/grimoire.svg",
  "PME-DEMO-002": "/images/corbeaux.svg",
  "PME-DEMO-003": "/images/archives.svg",
  "PME-DEMO-004": "/images/atlas-passages.svg",
  "PME-DEMO-005": "/images/herbier-nocturne.svg",
  "PME-DEMO-006": "/images/dernier-train.svg",
};

function formatMoney(value, currency = "EUR") {
  const amount = Number(value);
  if (!Number.isFinite(amount)) return "Montant non disponible";

  return new Intl.NumberFormat("fr-FR", {
    style: "currency",
    currency,
  }).format(amount);
}

function formatPrice(product) {
  return formatMoney(product.price, product.currency || "EUR");
}

function formatOrderDate(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Date indisponible";

  return new Intl.DateTimeFormat("fr-FR", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

function orderStatusLabel(status) {
  if (status === "PENDING_PAYMENT") return "En attente de paiement";
  return status || "Statut indisponible";
}

function Header({ auth, profile, cartCount, onLogin, onLogout }) {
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
        <a href="#panier">Mon panier <span className="nav-count">{cartCount}</span></a>
        <a href="#espace-client">Mes commandes</a>
        {profile?.roles?.includes("admin") && <a href="#administration">Administration</a>}
      </nav>

      <div className="header-account">
        {!auth.ready ? (
          <span className="session-hint">Vérification de la session…</span>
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
        ) : auth.error?.startsWith("La vérification de session OIDC a échoué") ? (
          <button
            className="button button-light button-small"
            onClick={() => window.location.reload()}
          >
            Réessayer la session <span aria-hidden="true">↻</span>
          </button>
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
        <p className="eyebrow"><span /> Cabinet des curiosités · Collection nocturne</p>
        <h1>Entrez là où les histoires <em>prennent vie.</em></h1>
        <p className="hero-description">
          Livres reliés, enquêtes illustrées et objets éditoriaux choisis pour les
          nuits où l'on préfère ouvrir une porte de plus.
        </p>
        <a className="button button-light" href="#catalogue">
          Franchir le seuil <span aria-hidden="true">↗</span>
        </a>
        <div className="hero-note">
          <span className="note-line" />
          Six ouvrages. Deux boutiques. Une seule porte à pousser.
        </div>
      </div>
      <div
        className="hero-art"
        role="img"
        aria-label="Un cabinet de curiosités en trois dimensions, ouvert sur un portail lumineux entouré de livres anciens."
      >
        <img className="hero-static-art" src="/images/hero-night.svg" alt="" aria-hidden="true" />
        <CuriosityScene />
        <div className="hero-stamp">
          <span>COLLECTION NOCTURNE</span>
          <strong>06 ARTEFACTS</strong>
          <small>ÉDITION 2026</small>
        </div>
        <span className="hero-scene-caption" aria-hidden="true">UN CABINET · SIX HISTOIRES · UNE PORTE</span>
      </div>
      <div className="hero-index" aria-hidden="true">01 / 06</div>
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

function ProductCard({ product, stock, stockLoading, cartQuantity, onOpen, onAdd }) {
  const image = PRODUCT_ART[product.sku] || "/images/archives.svg";
  const canAdd = Boolean(
    stock && stock.available && !stockLoading && cartQuantity < Math.min(stock.quantity, 99),
  );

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
        <div className="product-actions">
          <button
            className="button button-outline button-small"
            onClick={() => onAdd(product)}
            disabled={!canAdd}
          >
            {cartQuantity > 0 ? "Dans le panier · " + cartQuantity : "Ajouter au panier"}
            <span aria-hidden="true">＋</span>
          </button>
          <button className="text-link" onClick={() => onOpen(product)}>
            Voir la fiche <span aria-hidden="true">→</span>
          </button>
        </div>
      </div>
    </article>
  );
}

function ProductDialog({ product, stock, store, cartQuantity, onClose, onAdd }) {
  if (!product) return null;
  const image = PRODUCT_ART[product.sku] || "/images/archives.svg";
  const canAdd = Boolean(stock && stock.available && cartQuantity < Math.min(stock.quantity, 99));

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
        <div className="dialog-art-stage">
          <img
            className="dialog-art-fallback"
            src={image}
            alt={"Illustration de " + product.name}
          />
          <Suspense fallback={null}>
            <ProductArtifactScene product={product} />
          </Suspense>
        </div>
        <div className="dialog-copy">
          <p className="product-sku">{product.sku}</p>
          <h2 id="product-dialog-title">{product.name}</h2>
          <p>{product.description || "Une curiosité à découvrir."}</p>
          <strong className="dialog-price">{formatPrice(product)}</strong>
          <div className="dialog-stock">
            <span className="detail-label">Disponibilité dans cette boutique</span>
            <StockStatus stock={stock} loading={!stock} />
            {store && <small>{store.name} · {store.city}</small>}
          </div>
          <button
            className="button button-red dialog-add"
            disabled={!canAdd}
            onClick={() => {
              onAdd(product);
              onClose();
            }}
          >
            Ajouter au panier <span aria-hidden="true">＋</span>
          </button>
          <p className="dialog-footnote">
            Le stock est consulté pour la boutique sélectionnée.
          </p>
        </div>
      </section>
    </div>
  );
}

function CartSection({
  cart,
  store,
  auth,
  profile,
  submitting,
  error,
  notice,
  lastOrder,
  onQuantityChange,
  onRemove,
  onClear,
  onCheckout,
  onLogin,
}) {
  const canPlaceOrder = profile?.roles?.includes("customer") || false;
  const cartTotal = cart.length ? calculateCartTotal(cart) : 0;

  return (
    <section className="cart-section" id="panier">
      <div className="section-heading">
        <div>
          <p className="eyebrow"><span /> Votre sélection</p>
          <h2>Le panier <em>nocturne.</em></h2>
          <p className="section-description">
            Les quantités sont vérifiées une dernière fois au moment de la commande.
          </p>
        </div>
        <div className="catalogue-count">
          <strong>{String(cart.length).padStart(2, "0")}</strong>
          <span>référence{cart.length > 1 ? "s" : ""}<br />sélectionnée{cart.length > 1 ? "s" : ""}</span>
        </div>
      </div>

      {lastOrder && (
        <div className="order-confirmation" role="status">
          <span className="confirmation-symbol" aria-hidden="true">✓</span>
          <div>
            <strong>Commande enregistrée</strong>
            <p>
              Référence {lastOrder.id} · {formatMoney(lastOrder.total_amount, lastOrder.currency || "EUR")}
              {" · "}{formatOrderDate(lastOrder.created_at)}
            </p>
            <small>Statut : {orderStatusLabel(lastOrder.status)}. Aucun paiement bancaire n'a été effectué.</small>
          </div>
        </div>
      )}

      {notice && <p className="cart-notice" role="status">{notice}</p>}
      {error && <p className="order-error" role="alert">{error}</p>}

      {cart.length === 0 ? (
        <div className="cart-empty">
          <span aria-hidden="true">✧</span>
          <div>
            <strong>Ton panier est encore vide.</strong>
            <p>Choisis un ouvrage dans la boutique pour commencer ta sélection.</p>
          </div>
          <a className="text-link" href="#catalogue">Découvrir le catalogue →</a>
        </div>
      ) : (
        <div className="cart-layout">
          <div className="cart-items">
            {cart.map((item) => (
              <article className="cart-item" key={item.productId}>
                <img
                  src={PRODUCT_ART[item.product.sku] || "/images/archives.svg"}
                  alt=""
                />
                <div className="cart-item-copy">
                  <p className="product-sku">{item.product.sku}</p>
                  <h3>{item.product.name}</h3>
                  <span>{formatPrice(item.product)}</span>
                </div>
                <div className="quantity-control" aria-label={"Quantité de " + item.product.name}>
                  <button
                    type="button"
                    onClick={() => onQuantityChange(item.productId, item.quantity - 1)}
                    disabled={item.quantity <= 1}
                    aria-label="Diminuer la quantité"
                  >
                    −
                  </button>
                  <span>{item.quantity}</span>
                  <button
                    type="button"
                    onClick={() => onQuantityChange(item.productId, item.quantity + 1)}
                    disabled={item.quantity >= item.maxQuantity}
                    aria-label="Augmenter la quantité"
                  >
                    +
                  </button>
                </div>
                <strong className="cart-line-total">
                  {formatMoney(Number(item.product.price) * item.quantity, item.product.currency || "EUR")}
                </strong>
                <button
                  type="button"
                  className="remove-cart-item"
                  onClick={() => onRemove(item.productId)}
                >
                  Retirer
                </button>
              </article>
            ))}
          </div>

          <aside className="cart-summary">
            <p className="eyebrow"><span /> Récapitulatif</p>
            <div className="summary-row">
              <span>Magasin de retrait</span>
              <strong>{store ? store.name + " · " + store.city : "Non disponible"}</strong>
            </div>
            <div className="summary-row">
              <span>Articles</span>
              <strong>{getCartCount(cart)}</strong>
            </div>
            <div className="summary-total">
              <span>Sous-total indicatif</span>
              <strong>{formatMoney(cartTotal)}</strong>
            </div>
            <p className="summary-note">
              Le montant définitif est recalculé par l'API depuis les prix enregistrés dans le catalogue.
            </p>
            {!auth.ready ? (
              <button className="button button-red checkout-button" disabled>
                Vérification de la session…
              </button>
            ) : !auth.authenticated && auth.error?.startsWith("La vérification de session OIDC a échoué") ? (
              <button
                className="button button-red checkout-button"
                onClick={() => window.location.reload()}
              >
                Recharger la session <span aria-hidden="true">↻</span>
              </button>
            ) : !auth.authenticated ? (
              <button className="button button-red checkout-button" onClick={onLogin}>
                Se connecter pour commander <span aria-hidden="true">↗</span>
              </button>
            ) : !profile ? (
              <button className="button button-red checkout-button" disabled>
                Vérification du compte…
              </button>
            ) : !canPlaceOrder ? (
              <p className="role-warning" role="alert">
                Ce compte n'a pas le rôle client nécessaire pour créer une commande.
              </p>
            ) : (
              <button
                className="button button-red checkout-button"
                onClick={onCheckout}
                disabled={submitting || !store}
              >
                {submitting ? "Enregistrement…" : "Confirmer la commande"}
                {!submitting && <span aria-hidden="true">→</span>}
              </button>
            )}
            <button className="clear-cart-button" onClick={onClear} disabled={submitting}>
              Vider le panier
            </button>
            <small className="no-payment-note">
              Le paiement bancaire n'est pas activé sur ce parcours.
            </small>
          </aside>
        </div>
      )}
    </section>
  );
}

function OrderHistory({ authenticated, profile, orders, loading, error }) {
  if (!authenticated || !profile) return null;
  if (!profile.roles?.includes("customer")) return null;

  return (
    <div className="order-history">
      <div className="history-heading">
        <div>
          <p className="eyebrow"><span /> Votre espace</p>
          <h3>Mes commandes</h3>
        </div>
        <span>{orders.length} commande{orders.length > 1 ? "s" : ""}</span>
      </div>

      {loading ? (
        <p className="history-empty">Chargement de ton historique…</p>
      ) : error ? (
        <p className="inline-error" role="alert">{error}</p>
      ) : orders.length === 0 ? (
        <p className="history-empty">Aucune commande pour le moment. Tes prochaines commandes apparaîtront ici.</p>
      ) : (
        <div className="order-list">
          {orders.map((order) => (
            <article className="order-card" key={order.id}>
              <div className="order-card-heading">
                <strong>Commande · {order.id.slice(0, 8).toUpperCase()}</strong>
                <span>{formatOrderDate(order.created_at)}</span>
              </div>
              <ul>
                {order.items.map((item) => (
                  <li key={item.id}>
                    <span>{item.product_name} · {item.quantity} × {formatMoney(item.unit_price, order.currency)}</span>
                    <strong>{formatMoney(item.line_total, order.currency)}</strong>
                  </li>
                ))}
              </ul>
              <div className="order-card-total">
                <span>{orderStatusLabel(order.status)}</span>
                <strong>{formatMoney(order.total_amount, order.currency)}</strong>
              </div>
            </article>
          ))}
        </div>
      )}
      <p className="history-note">
        Les commandes et leur historique sont conservés par l'API et filtrés selon ton identité Keycloak. Le paiement bancaire n'est pas activé sur ce parcours.
      </p>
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
  const [catalogueRefreshKey, setCatalogueRefreshKey] = useState(0);
  const [stockLoading, setStockLoading] = useState(false);
  const [stockRefreshKey, setStockRefreshKey] = useState(0);
  const [catalogueError, setCatalogueError] = useState("");
  const [search, setSearch] = useState("");
  const [selectedProduct, setSelectedProduct] = useState(null);
  const [profile, setProfile] = useState(null);
  const [profileError, setProfileError] = useState("");
  const [actionError, setActionError] = useState("");
  const [cart, setCart] = useState([]);
  const [cartStoreId, setCartStoreId] = useState("");
  const [cartNotice, setCartNotice] = useState("");
  const [orderError, setOrderError] = useState("");
  const [submittingOrder, setSubmittingOrder] = useState(false);
  const [lastOrder, setLastOrder] = useState(null);
  const [orders, setOrders] = useState([]);
  const [ordersLoading, setOrdersLoading] = useState(false);
  const [ordersError, setOrdersError] = useState("");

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
  }, [catalogueRefreshKey]);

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
  }, [products, selectedStoreId, stockRefreshKey]);

  useEffect(() => {
    if (!auth.ready || !auth.authenticated) {
      setProfile(null);
      setProfileError("");
      setOrders([]);
      setOrdersError("");
      setOrdersLoading(false);
      return undefined;
    }

    let active = true;

    async function loadAccount() {
      try {
        const token = await auth.getAccessToken();
        if (!token) throw new Error("Le jeton de session n'est plus disponible.");

        const currentUser = await getProtectedJson("/auth/me", token);
        if (!active) return;
        setProfile(currentUser);
        setProfileError("");

        if (currentUser.roles?.includes("customer")) {
          setOrdersLoading(true);
          try {
            const orderRows = await getProtectedJson("/orders?limit=20&offset=0", token);
            if (active) {
              setOrders(orderRows);
              setOrdersError("");
            }
          } catch (error) {
            if (active) setOrdersError(error.message || "L'historique n'a pas pu être chargé.");
          } finally {
            if (active) setOrdersLoading(false);
          }
        } else {
          setOrders([]);
          setOrdersError("");
          setOrdersLoading(false);
        }
      } catch (error) {
        if (active) {
          setProfile(null);
          setProfileError(error.message || "Le profil n'a pas pu être vérifié.");
          setOrdersLoading(false);
        }
      }
    }

    loadAccount();
    return () => {
      active = false;
    };
  }, [auth.ready, auth.authenticated, auth.getAccessToken]);

  const selectedStore = stores.find((store) => store.id === selectedStoreId) || null;
  const cartStore = stores.find((store) => store.id === cartStoreId) || null;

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

  function handleAddToCart(product) {
    try {
      const stock = availability[product.id];
      const nextCart = addProductToCart(cart, product, stock?.quantity);
      if (cart.length === 0) setCartStoreId(selectedStoreId);
      setCart(nextCart);
      setCartNotice(product.name + " a été ajouté au panier.");
      setOrderError("");
    } catch (error) {
      setOrderError(error.message || "Cet article n'a pas pu être ajouté.");
    }
  }

  function handleQuantityChange(productId, quantity) {
    try {
      setCart(updateCartItemQuantity(cart, productId, quantity));
      setOrderError("");
    } catch (error) {
      setOrderError(error.message || "La quantité n'a pas pu être modifiée.");
    }
  }

  function handleRemoveFromCart(productId) {
    const nextCart = removeCartItem(cart, productId);
    setCart(nextCart);
    if (nextCart.length === 0) setCartStoreId("");
    setOrderError("");
    setCartNotice("L'article a été retiré du panier.");
  }

  function handleClearCart() {
    setCart([]);
    setCartStoreId("");
    setOrderError("");
    setCartNotice("Le panier a été vidé.");
  }

  async function handleCheckout() {
    if (!auth.ready || submittingOrder) return;
    if (!auth.authenticated) {
      await handleLogin();
      return;
    }
    if (!profile?.roles?.includes("customer")) {
      setOrderError("Ton compte doit posséder le rôle customer pour créer une commande.");
      return;
    }

    setSubmittingOrder(true);
    setOrderError("");
    setCartNotice("");

    try {
      const token = await auth.getAccessToken();
      if (!token) throw new Error("La session a expiré. Reconnecte-toi puis réessaie.");

      const payload = buildOrderPayload(cart, cartStoreId);
      const createdOrder = await postProtectedJson("/orders", token, payload);
      setLastOrder(createdOrder);
      setCart([]);
      setCartStoreId("");
      setCartNotice("La commande a bien été enregistrée.");
      setStockRefreshKey((value) => value + 1);

      try {
        const orderRows = await getProtectedJson("/orders?limit=20&offset=0", token);
        setOrders(orderRows);
        setOrdersError("");
      } catch (error) {
        setOrdersError(error.message || "La commande est créée, mais l'historique n'a pas pu être actualisé.");
      }
    } catch (error) {
      setOrderError(
        (error.message || "La commande n'a pas pu être enregistrée.")
        + " Le panier a été conservé : vérifie les disponibilités avant de réessayer.",
      );
    } finally {
      setSubmittingOrder(false);
    }
  }

  const cartCount = getCartCount(cart);

  return (
    <>
      <Header
        auth={auth}
        profile={profile}
        cartCount={cartCount}
        onLogin={handleLogin}
        onLogout={handleLogout}
      />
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
                disabled={stores.length === 0 || cart.length > 0}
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
              Disponibilités du magasin : <strong>{selectedStore.name}</strong>.
              {cart.length > 0 && " Vide le panier pour changer de magasin."}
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
                  cartQuantity={cart.find((item) => item.productId === product.id)?.quantity || 0}
                  onOpen={setSelectedProduct}
                  onAdd={handleAddToCart}
                />
              ))}
            </div>
          )}
        </section>

        <CartSection
          cart={cart}
          store={cartStore}
          auth={auth}
          profile={profile}
          submitting={submittingOrder}
          error={orderError}
          notice={cartNotice}
          lastOrder={lastOrder}
          onQuantityChange={handleQuantityChange}
          onRemove={handleRemoveFromCart}
          onClear={handleClearCart}
          onCheckout={handleCheckout}
          onLogin={handleLogin}
        />

        {profile?.roles?.includes("admin") && (
          <AdminPanel
            auth={auth}
            stores={stores}
            onCatalogueChanged={() => setCatalogueRefreshKey((value) => value + 1)}
          />
        )}

        <section className="account-panel" id="espace-client">
          <div className="account-symbol" aria-hidden="true">✧</div>
          <div>
            <p className="eyebrow">Votre espace</p>
            <h2>Les portes sont ouvertes<br />aux <em>curieux.</em></h2>
            <p>
              Connecte-toi pour retrouver tes commandes. La création d'une commande
              est réservée aux comptes qui possèdent le rôle client.
            </p>

            {!auth.ready ? (
              <span className="session-hint">Vérification de la session Keycloak…</span>
            ) : auth.authenticated && profile ? (
              <div className="profile-summary" role="status">
                <strong>Bienvenue, {profile.username || "membre"}.</strong>
                <span>Rôle(s) : {(profile.roles || []).join(", ") || "aucun rôle"}</span>
              </div>
            ) : auth.authenticated ? (
              <span className="session-hint">Vérification du compte…</span>
            ) : auth.error?.startsWith("La vérification de session OIDC a échoué") ? (
              <button
                className="button button-light"
                onClick={() => window.location.reload()}
              >
                Recharger la connexion <span aria-hidden="true">↻</span>
              </button>
            ) : (
              <button className="button button-light" onClick={handleLogin}>
                Se connecter avec Keycloak <span aria-hidden="true">↗</span>
              </button>
            )}

            {profileError && <p className="inline-error" role="alert">{profileError}</p>}
            {auth.error && <p className="inline-error" role="status">{auth.error}</p>}
            {actionError && <p className="inline-error" role="alert">{actionError}</p>}

            <OrderHistory
              authenticated={auth.authenticated}
              profile={profile}
              orders={orders}
              loading={ordersLoading}
              error={ordersError}
            />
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
        <p>Livres de collection, récits illustrés et curiosités éditoriales. Le paiement bancaire n'est pas encore activé.</p>
        <a href="#accueil" className="back-top">Retour en haut ↑</a>
      </footer>

      <ProductDialog
        product={selectedProduct}
        stock={selectedProduct ? availability[selectedProduct.id] : null}
        store={selectedStore}
        cartQuantity={selectedProduct ? (cart.find((item) => item.productId === selectedProduct.id)?.quantity || 0) : 0}
        onAdd={handleAddToCart}
        onClose={() => setSelectedProduct(null)}
      />
    </>
  );
}
