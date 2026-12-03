import { useCallback, useEffect, useState } from "react";

import {
  getProtectedJson,
  postProtectedJson,
  putProtectedJson,
} from "../api/client.js";

const EMPTY_PRODUCT = {
  sku: "",
  name: "",
  description: "",
  price: "",
  currency: "EUR",
  is_active: true,
};

function formatMoney(value, currency = "EUR") {
  return new Intl.NumberFormat("fr-FR", {
    style: "currency",
    currency,
  }).format(Number(value));
}

function formatDate(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Date indisponible";
  return new Intl.DateTimeFormat("fr-FR", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

function AdminFeedback({ error, notice }) {
  if (!error && !notice) return null;
  return (
    <div className={error ? "admin-feedback admin-feedback-error" : "admin-feedback admin-feedback-success"}
      role={error ? "alert" : "status"}
    >
      {error || notice}
    </div>
  );
}

export default function AdminPanel({ auth, stores, onCatalogueChanged }) {
  const [products, setProducts] = useState([]);
  const [selectedStoreId, setSelectedStoreId] = useState(stores[0]?.id || "");
  const [selectedProductId, setSelectedProductId] = useState("");
  const [stocks, setStocks] = useState([]);
  const [movements, setMovements] = useState([]);
  const [productForm, setProductForm] = useState(EMPTY_PRODUCT);
  const [editingProductId, setEditingProductId] = useState(null);
  const [stockDelta, setStockDelta] = useState("1");
  const [stockReason, setStockReason] = useState("");
  const [productsLoading, setProductsLoading] = useState(true);
  const [stocksLoading, setStocksLoading] = useState(false);
  const [savingProduct, setSavingProduct] = useState(false);
  const [savingStock, setSavingStock] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [stockRefreshKey, setStockRefreshKey] = useState(0);

  useEffect(() => {
    if (!selectedStoreId && stores[0]?.id) setSelectedStoreId(stores[0].id);
  }, [stores, selectedStoreId]);

  const loadProducts = useCallback(async () => {
    setProductsLoading(true);
    try {
      const token = await auth.getAccessToken();
      if (!token) throw new Error("La session administrateur a expiré.");
      const rows = await getProtectedJson("/admin/products?limit=100", token);
      setProducts(rows);
      setError("");
    } catch (loadError) {
      setError(loadError.message || "Le catalogue administrateur est indisponible.");
    } finally {
      setProductsLoading(false);
    }
  }, [auth.getAccessToken]);

  useEffect(() => {
    loadProducts();
  }, [loadProducts]);

  useEffect(() => {
    if (!selectedProductId && products.length > 0) {
      setSelectedProductId(products[0].id);
    }
  }, [products, selectedProductId]);

  const loadStockData = useCallback(async () => {
    if (!selectedStoreId) {
      setStocks([]);
      setMovements([]);
      return;
    }

    setStocksLoading(true);
    try {
      const token = await auth.getAccessToken();
      if (!token) throw new Error("La session administrateur a expiré.");

      const stockRows = await getProtectedJson(
        "/admin/stores/" + selectedStoreId + "/stocks?limit=100",
        token,
      );
      setStocks(stockRows);

      if (selectedProductId) {
        const movementRows = await getProtectedJson(
          "/admin/stores/" + selectedStoreId
            + "/movements?product_id=" + encodeURIComponent(selectedProductId)
            + "&limit=30",
          token,
        );
        setMovements(movementRows);
      } else {
        setMovements([]);
      }
    } catch (loadError) {
      setError(loadError.message || "Les stocks n'ont pas pu être chargés.");
    } finally {
      setStocksLoading(false);
    }
  }, [auth.getAccessToken, selectedStoreId, selectedProductId]);

  useEffect(() => {
    loadStockData();
  }, [loadStockData, stockRefreshKey]);

  function updateProductField(event) {
    const { name, value, type, checked } = event.target;
    setProductForm((current) => ({
      ...current,
      [name]: type === "checkbox" ? checked : value,
    }));
  }

  function startProductEdit(product) {
    setEditingProductId(product.id);
    setProductForm({
      sku: product.sku,
      name: product.name,
      description: product.description || "",
      price: String(product.price),
      currency: product.currency || "EUR",
      is_active: product.is_active,
    });
    setError("");
    setNotice("Modification de « " + product.name + " ».");
  }

  function resetProductForm() {
    setEditingProductId(null);
    setProductForm(EMPTY_PRODUCT);
    setError("");
    setNotice("");
  }

  async function saveProduct(event) {
    event.preventDefault();
    if (savingProduct) return;

    setSavingProduct(true);
    setError("");
    setNotice("");
    try {
      const token = await auth.getAccessToken();
      if (!token) throw new Error("La session administrateur a expiré.");

      const payload = {
        sku: productForm.sku.trim(),
        name: productForm.name.trim(),
        description: productForm.description.trim() || null,
        price: productForm.price,
        currency: productForm.currency.trim().toUpperCase(),
        is_active: productForm.is_active,
      };

      if (editingProductId) {
        await putProtectedJson("/admin/products/" + editingProductId, token, payload);
        setNotice("Le produit a été mis à jour.");
      } else {
        await postProtectedJson("/admin/products", token, payload);
        setNotice("Le produit a été créé. Ses stocks sont initialisés à zéro.");
      }

      setEditingProductId(null);
      setProductForm(EMPTY_PRODUCT);
      await loadProducts();
      onCatalogueChanged?.();
      setStockRefreshKey((value) => value + 1);
    } catch (saveError) {
      setError(saveError.message || "Le produit n'a pas pu être enregistré.");
    } finally {
      setSavingProduct(false);
    }
  }

  async function adjustStock(event) {
    event.preventDefault();
    if (savingStock) return;

    const delta = Number(stockDelta);
    if (!Number.isInteger(delta) || delta === 0) {
      setError("Saisis une variation entière différente de zéro.");
      return;
    }
    if (!selectedStoreId || !selectedProductId) {
      setError("Sélectionne un magasin et un produit.");
      return;
    }

    setSavingStock(true);
    setError("");
    setNotice("");
    try {
      const token = await auth.getAccessToken();
      if (!token) throw new Error("La session administrateur a expiré.");

      await postProtectedJson(
        "/admin/stores/" + selectedStoreId
          + "/products/" + selectedProductId + "/adjustments",
        token,
        { delta, reason: stockReason.trim() },
      );

      setNotice(
        delta > 0
          ? delta + " unité(s) ajoutée(s) au stock."
          : Math.abs(delta) + " unité(s) retirée(s) du stock.",
      );
      setStockDelta("1");
      setStockReason("");
      setStockRefreshKey((value) => value + 1);
      onCatalogueChanged?.();
    } catch (adjustError) {
      setError(adjustError.message || "Le stock n'a pas pu être ajusté.");
    } finally {
      setSavingStock(false);
    }
  }

  const selectedProduct = products.find((product) => product.id === selectedProductId);
  const selectedStock = stocks.find((stock) => stock.product_id === selectedProductId);

  return (
    <section className="admin-section" id="administration" aria-labelledby="admin-title">
      <div className="admin-heading">
        <div>
          <p className="eyebrow"><span /> Accès réservé · rôle admin</p>
          <h2 id="admin-title">Les coulisses <em>du cabinet.</em></h2>
          <p className="section-description">
            Gère les ouvrages, les disponibilités et garde la trace de chaque mouvement.
          </p>
        </div>
        <span className="admin-seal" aria-hidden="true">PME<br />ADMIN</span>
      </div>

      <AdminFeedback error={error} notice={notice} />

      <div className="admin-layout">
        <section className="admin-card" aria-labelledby="admin-products-title">
          <div className="admin-card-heading">
            <div>
              <p className="eyebrow"><span /> Collection</p>
              <h3 id="admin-products-title">Catalogue</h3>
            </div>
            <span className="admin-count">{products.length} produit(s)</span>
          </div>

          <form className="admin-product-form" onSubmit={saveProduct}>
            <div className="admin-form-heading">
              <strong>{editingProductId ? "Modifier un ouvrage" : "Ajouter un ouvrage"}</strong>
              {editingProductId && (
                <button className="admin-text-button" type="button" onClick={resetProductForm}>
                  Annuler
                </button>
              )}
            </div>

            <div className="admin-form-grid">
              <label className="admin-field">
                <span>SKU</span>
                <input
                  name="sku"
                  value={productForm.sku}
                  onChange={updateProductField}
                  required
                  maxLength="64"
                  pattern="[A-Za-z0-9][A-Za-z0-9._-]*"
                  placeholder="PME-NEW-001"
                  autoComplete="off"
                />
              </label>
              <label className="admin-field">
                <span>Nom du produit</span>
                <input
                  name="name"
                  value={productForm.name}
                  onChange={updateProductField}
                  required
                  maxLength="180"
                  placeholder="Le livre des seuils"
                />
              </label>
              <label className="admin-field admin-field-wide">
                <span>Description</span>
                <textarea
                  name="description"
                  value={productForm.description}
                  onChange={updateProductField}
                  rows="3"
                  maxLength="5000"
                  placeholder="Quelques mots pour présenter cet ouvrage…"
                />
              </label>
              <label className="admin-field">
                <span>Prix</span>
                <input
                  name="price"
                  type="number"
                  min="0"
                  max="99999999.99"
                  step="0.01"
                  value={productForm.price}
                  onChange={updateProductField}
                  required
                  placeholder="19.90"
                />
              </label>
              <label className="admin-field">
                <span>Devise (ISO)</span>
                <input
                  name="currency"
                  value={productForm.currency}
                  onChange={updateProductField}
                  required
                  minLength="3"
                  maxLength="3"
                  pattern="[A-Za-z]{3}"
                  placeholder="EUR"
                />
              </label>
            </div>

            {editingProductId && (
              <label className="admin-checkbox">
                <input
                  name="is_active"
                  type="checkbox"
                  checked={productForm.is_active}
                  onChange={updateProductField}
                />
                <span>Produit visible dans le catalogue public</span>
              </label>
            )}

            <button className="button button-red admin-submit" type="submit" disabled={savingProduct}>
              {savingProduct ? "Enregistrement…" : editingProductId ? "Enregistrer les modifications" : "Créer le produit"}
            </button>
          </form>

          <div className="admin-table-heading">
            <strong>Ouvrages enregistrés</strong>
            <button
              className="admin-text-button"
              type="button"
              onClick={loadProducts}
              disabled={productsLoading}
            >
              Actualiser
            </button>
          </div>

          {productsLoading ? (
            <p className="admin-empty">Chargement du catalogue administrateur…</p>
          ) : products.length === 0 ? (
            <p className="admin-empty">Aucun produit enregistré.</p>
          ) : (
            <div className="admin-table-wrap">
              <table className="admin-table">
                <thead>
                  <tr>
                    <th scope="col">Ouvrage</th>
                    <th scope="col">Prix</th>
                    <th scope="col">État</th>
                    <th scope="col">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {products.map((product) => (
                    <tr key={product.id}>
                      <td>
                        <strong>{product.name}</strong>
                        <small>{product.sku}</small>
                      </td>
                      <td>{formatMoney(product.price, product.currency)}</td>
                      <td>
                        <span className={product.is_active ? "admin-state admin-state-active" : "admin-state admin-state-inactive"}>
                          {product.is_active ? "Actif" : "Inactif"}
                        </span>
                      </td>
                      <td>
                        <button
                          className="admin-text-button"
                          type="button"
                          onClick={() => startProductEdit(product)}
                        >
                          Modifier
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="admin-footnote">
            Un produit désactivé reste conservé pour préserver l'historique des commandes.
          </p>
        </section>

        <section className="admin-card" aria-labelledby="admin-stocks-title">
          <div className="admin-card-heading">
            <div>
              <p className="eyebrow"><span /> Inventaire</p>
              <h3 id="admin-stocks-title">Stocks & mouvements</h3>
            </div>
            <span className="admin-count">{stocks.length} ligne(s)</span>
          </div>

          <label className="admin-field">
            <span>Magasin</span>
            <select
              value={selectedStoreId}
              onChange={(event) => {
                setSelectedStoreId(event.target.value);
                setMovements([]);
              }}
              disabled={stores.length === 0}
            >
              {stores.map((store) => (
                <option key={store.id} value={store.id}>
                  {store.name} — {store.city}
                </option>
              ))}
            </select>
          </label>

          {stocksLoading ? (
            <p className="admin-empty">Lecture des quantités…</p>
          ) : stocks.length === 0 ? (
            <p className="admin-empty">Aucune ligne de stock pour ce magasin.</p>
          ) : (
            <div className="admin-table-wrap">
              <table className="admin-table admin-stock-table">
                <thead>
                  <tr>
                    <th scope="col">Produit</th>
                    <th scope="col">Quantité</th>
                    <th scope="col">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {stocks.map((stock) => (
                    <tr key={stock.product_id} className={stock.product_id === selectedProductId ? "admin-row-selected" : ""}>
                      <td>
                        <strong>{stock.product_name}</strong>
                        <small>{stock.sku}{!stock.is_active ? " · inactif" : ""}</small>
                      </td>
                      <td className="admin-quantity">{stock.quantity}</td>
                      <td>
                        <button
                          type="button"
                          className="admin-text-button"
                          onClick={() => setSelectedProductId(stock.product_id)}
                        >
                          Ajuster
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <form className="admin-stock-form" onSubmit={adjustStock}>
            <div className="admin-form-heading">
              <strong>Ajuster une quantité</strong>
            </div>
            <label className="admin-field">
              <span>Produit concerné</span>
              <select
                value={selectedProductId}
                onChange={(event) => setSelectedProductId(event.target.value)}
                required
                disabled={stocks.length === 0}
              >
                {stocks.map((stock) => (
                  <option key={stock.product_id} value={stock.product_id}>
                    {stock.sku} — {stock.product_name}
                  </option>
                ))}
              </select>
            </label>
            <div className="admin-form-grid">
              <label className="admin-field">
                <span>Variation entière (+ / −)</span>
                <input
                  type="number"
                  step="1"
                  min="-1000000"
                  max="1000000"
                  value={stockDelta}
                  onChange={(event) => setStockDelta(event.target.value)}
                  required
                />
              </label>
              <label className="admin-field">
                <span>Quantité actuelle</span>
                <input value={selectedStock ? String(selectedStock.quantity) : "—"} readOnly />
              </label>
              <label className="admin-field admin-field-wide">
                <span>Motif obligatoire</span>
                <input
                  value={stockReason}
                  onChange={(event) => setStockReason(event.target.value)}
                  required
                  minLength="3"
                  maxLength="200"
                  placeholder="Réception, inventaire, retour…"
                />
              </label>
            </div>
            <button className="button button-red admin-submit" type="submit" disabled={savingStock || stocks.length === 0}>
              {savingStock ? "Mise à jour…" : "Valider le mouvement"}
            </button>
          </form>

          <div className="admin-table-heading">
            <strong>Historique du produit sélectionné</strong>
            <span className="admin-count">{movements.length} mouvement(s)</span>
          </div>
          {movements.length === 0 ? (
            <p className="admin-empty">Aucun mouvement enregistré pour ce produit.</p>
          ) : (
            <div className="admin-table-wrap">
              <table className="admin-table admin-movement-table">
                <thead>
                  <tr>
                    <th scope="col">Date</th>
                    <th scope="col">Variation</th>
                    <th scope="col">Motif</th>
                  </tr>
                </thead>
                <tbody>
                  {movements.map((movement) => (
                    <tr key={movement.id}>
                      <td>{formatDate(movement.created_at)}</td>
                      <td className={movement.delta > 0 ? "admin-delta-positive" : "admin-delta-negative"}>
                        {movement.delta > 0 ? "+" : ""}{movement.delta}
                        <small>{movement.quantity_before} → {movement.quantity_after}</small>
                      </td>
                      <td>{movement.reason}<small>Acteur · {movement.actor_sub.slice(0, 8)}</small></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="admin-footnote">
            Chaque mouvement est enregistré dans la même transaction que l'ajustement du stock.
          </p>
        </section>
      </div>
    </section>
  );
}
