import assert from "node:assert/strict";
import test from "node:test";

import {
  addProductToCart,
  buildOrderPayload,
  calculateCartTotal,
  getCartCount,
  removeCartItem,
  updateCartItemQuantity,
} from "../src/cart.js";

const grimoire = {
  id: "product-1",
  sku: "PME-DEMO-001",
  name: "Le Grimoire des ombres",
  price: "14.90",
  currency: "EUR",
};

const corbeaux = {
  id: "product-2",
  sku: "PME-DEMO-002",
  name: "La Nuit des corbeaux",
  price: "9.50",
  currency: "EUR",
};

test("ajoute un produit et incrémente sa quantité sans créer de doublon", () => {
  const once = addProductToCart([], grimoire, 4);
  const twice = addProductToCart(once, grimoire, 4);

  assert.equal(twice.length, 1);
  assert.equal(twice[0].quantity, 2);
  assert.equal(twice[0].maxQuantity, 4);
});

test("refuse une quantité supérieure au stock et à la limite API", () => {
  const one = addProductToCart([], grimoire, 1);
  assert.throws(() => addProductToCart(one, grimoire, 1), /quantité disponible/i);

  let cart = [];
  for (let index = 0; index < 99; index += 1) {
    cart = addProductToCart(cart, grimoire, 120);
  }
  assert.equal(cart[0].quantity, 99);
  assert.throws(() => addProductToCart(cart, grimoire, 120), /quantité disponible/i);
});

test("modifie une quantité dans la limite de stock enregistrée", () => {
  const cart = addProductToCart([], grimoire, 5);
  const updated = updateCartItemQuantity(cart, grimoire.id, 3);

  assert.equal(updated[0].quantity, 3);
  assert.throws(() => updateCartItemQuantity(cart, grimoire.id, 6), /comprise entre/i);
  assert.throws(() => updateCartItemQuantity(cart, grimoire.id, 0), /comprise entre/i);
});

test("retire une ligne du panier", () => {
  const cart = addProductToCart(addProductToCart([], grimoire, 4), corbeaux, 3);
  const updated = removeCartItem(cart, grimoire.id);

  assert.equal(updated.length, 1);
  assert.equal(updated[0].productId, corbeaux.id);
  assert.equal(getCartCount(updated), 1);
});

test("calcule le sous-total à partir des prix catalogue", () => {
  const cart = addProductToCart(addProductToCart([], grimoire, 4), corbeaux, 3);
  const withTwoGrimoires = updateCartItemQuantity(cart, grimoire.id, 2);

  assert.equal(calculateCartTotal(withTwoGrimoires), 39.3);
});

test("construit une demande API sans prix envoyé par le navigateur", () => {
  const cart = addProductToCart(addProductToCart([], grimoire, 4), corbeaux, 3);
  const payload = buildOrderPayload(cart, "store-123");

  assert.deepEqual(payload, {
    store_id: "store-123",
    items: [
      { product_id: "product-1", quantity: 1 },
      { product_id: "product-2", quantity: 1 },
    ],
  });
  assert.equal("price" in payload.items[0], false);
  assert.throws(() => buildOrderPayload([], "store-123"), /panier est vide/i);
  assert.throws(() => buildOrderPayload(cart, ""), /choisis un magasin/i);
});
