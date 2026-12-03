export function addProductToCart(cart, product, availableQuantity) {
  if (!product || typeof product.id !== "string") {
    throw new Error("Ce produit ne peut pas être ajouté au panier.");
  }

  const stock = Number(availableQuantity);
  const maxQuantity = Math.min(stock, 99);
  if (!Number.isInteger(maxQuantity) || maxQuantity < 1) {
    throw new Error("Ce produit n'est pas disponible dans ce magasin.");
  }

  const current = cart.find((item) => item.productId === product.id);
  const nextQuantity = (current?.quantity || 0) + 1;
  if (nextQuantity > maxQuantity) {
    throw new Error("La quantité disponible pour ce produit est déjà dans le panier.");
  }

  if (current) {
    return cart.map((item) =>
      item.productId === product.id
        ? { ...item, quantity: nextQuantity, maxQuantity }
        : item,
    );
  }

  return [...cart, { productId: product.id, product, quantity: 1, maxQuantity }];
}

export function updateCartItemQuantity(cart, productId, requestedQuantity) {
  const item = cart.find((entry) => entry.productId === productId);
  if (!item) throw new Error("Cet article n'est plus dans le panier.");

  const quantity = Number(requestedQuantity);
  if (!Number.isInteger(quantity) || quantity < 1 || quantity > item.maxQuantity) {
    throw new Error("La quantité doit être comprise entre 1 et " + item.maxQuantity + ".");
  }

  return cart.map((entry) =>
    entry.productId === productId ? { ...entry, quantity } : entry,
  );
}

export function removeCartItem(cart, productId) {
  return cart.filter((item) => item.productId !== productId);
}

export function getCartCount(cart) {
  return cart.reduce((total, item) => total + item.quantity, 0);
}

export function calculateCartTotal(cart) {
  const totalCents = cart.reduce((total, item) => {
    const price = Number(item.product.price);
    if (!Number.isFinite(price) || price < 0) {
      throw new Error("Un prix du panier n'est pas valide.");
    }
    return total + Math.round(price * 100) * item.quantity;
  }, 0);

  return totalCents / 100;
}

export function buildOrderPayload(cart, storeId) {
  if (!storeId) throw new Error("Choisis un magasin avant de commander.");
  if (!Array.isArray(cart) || cart.length === 0) {
    throw new Error("Le panier est vide.");
  }

  return {
    store_id: storeId,
    items: cart.map((item) => ({
      product_id: item.productId,
      quantity: item.quantity,
    })),
  };
}
