import { randomBytes } from "node:crypto";
import { expect, test } from "@playwright/test";

const API_URL = process.env.E2E_API_URL || "http://127.0.0.1:8000";

function requiredEnvironment(name) {
  const value = process.env[name];
  if (!value) {
    throw new Error(`La variable ${name} n'est pas définie par le global setup.`);
  }
  return value;
}

async function signIn(page, username, password, { navigate = true } = {}) {
  if (navigate) await page.goto("/");
  await page.locator(".header-account").getByRole("button", {
    name: /Se connecter/,
  }).click();

  // Une session SSO Keycloak existante peut retourner directement à la boutique.
  // Sans session IdP, le formulaire d'identification doit être rempli.
  const usernameField = page.locator('input[name="username"]');
  const loginPromptVisible = await usernameField
    .waitFor({ state: "visible", timeout: 8_000 })
    .then(() => true)
    .catch(() => false);
  if (loginPromptVisible) {
    await usernameField.fill(username);
    await page.locator('input[name="password"]').fill(password);
    await page.locator("#kc-login").click();
  }

  await expect(page.locator(".account-name")).toContainText(username, {
    timeout: 30_000,
  });
  await expect(page.locator(".profile-summary")).toContainText(
    `Bienvenue, ${username}.`,
    { timeout: 30_000 },
  );
}

test.describe("Parcours réels de la boutique", () => {
  test("la boutique ne contacte pas Keycloak avant une demande de connexion", async ({ page }) => {
    const oidcRequests = [];
    page.on("request", (browserRequest) => {
      const url = new URL(browserRequest.url());
      if (
        url.pathname.startsWith("/realms/pme/") ||
        /3p-cookies|silent-check-sso\.html/i.test(url.pathname)
      ) {
        oidcRequests.push(url.pathname);
      }
    });

    await page.goto("/");
    await expect(page.locator(".header-account").getByRole("button", {
      name: /Se connecter/,
    })).toBeVisible();
    await expect(page.locator(".product-card")).toHaveCount(6);
    expect(oidcRequests).toEqual([]);
  });

  test("Keycloak refuse un mot de passe incorrect", async ({ page }) => {
    const username = requiredEnvironment("E2E_CUSTOMER_USERNAME");
    const password = requiredEnvironment("E2E_CUSTOMER_PASSWORD");

    await page.goto("/");
    await page.locator(".header-account").getByRole("button", {
      name: /Se connecter/,
    }).click();

    const usernameField = page.locator('input[name="username"]');
    await expect(usernameField).toBeVisible({ timeout: 20_000 });
    await usernameField.fill(username);
    await page.locator('input[name="password"]').fill(`${password}-incorrect`);
    await page.locator("#kc-login").click();

    await expect(page.locator("#input-error")).toBeVisible({ timeout: 20_000 });
  });

  test("un client se connecte, commande un article et ne peut pas accéder à l'administration", async ({
    page,
    request,
  }) => {
    const username = requiredEnvironment("E2E_CUSTOMER_USERNAME");
    const password = requiredEnvironment("E2E_CUSTOMER_PASSWORD");
    let customerAuthorization = "";
    let hasCustomerAuthorization = false;

    page.on("request", (browserRequest) => {
      if (browserRequest.url().includes("/api/auth/me")) {
        customerAuthorization = browserRequest.headers().authorization || "";
        hasCustomerAuthorization = Boolean(customerAuthorization);
      }
    });

    const anonymousResponse = await request.get(
      `${API_URL}/admin/products?limit=100`,
    );
    expect(anonymousResponse.status()).toBe(401);

    await signIn(page, username, password);

    // Les jetons restent en mémoire : après un rechargement, la reconnexion
    // repasse par une redirection de premier niveau vers la session SSO Keycloak.
    await page.reload();
    await expect(page.locator(".header-account").getByRole("button", {
      name: /Se connecter/,
    })).toBeVisible({ timeout: 15_000 });
    await signIn(page, username, password, { navigate: false });

    await expect(
      page.getByRole("link", { name: "Administration" }),
    ).toHaveCount(0);
    await expect(page.locator("#administration")).toHaveCount(0);

    await expect.poll(() => hasCustomerAuthorization).toBe(true);
    const forbiddenResponse = await request.get(
      `${API_URL}/admin/products?limit=100`,
      { headers: { Authorization: customerAuthorization } },
    );
    expect(forbiddenResponse.status()).toBe(403);

    const productCard = page.locator(".product-card").filter({
      hasText: "PME-DEMO-001",
    });
    await expect(productCard).toBeVisible();
    const addButton = productCard.getByRole("button", {
      name: /Ajouter au panier/,
    });
    await expect(addButton).toBeEnabled();
    await addButton.click();

    const cartItem = page.locator("#panier .cart-item");
    await expect(cartItem).toHaveCount(1);

    await cartItem.getByRole("button", {
      name: "Augmenter la quantité",
    }).click();
    await expect(cartItem.locator(".quantity-control span")).toHaveText("2");
    await cartItem.getByRole("button", {
      name: "Diminuer la quantité",
    }).click();
    await expect(cartItem.locator(".quantity-control span")).toHaveText("1");

    await page.locator("#panier").getByRole("button", {
      name: "Confirmer la commande",
    }).click();

    await expect(page.locator(".order-confirmation")).toContainText(
      "Commande enregistrée",
      { timeout: 20_000 },
    );
    await expect(page.locator("#espace-client .order-card")).toHaveCount(1);

    await page.locator(".header-account").getByRole("button", {
      name: "Déconnexion",
    }).click();
    await expect(
      page.locator(".header-account").getByRole("button", {
        name: /Se connecter/,
      }),
    ).toBeVisible({ timeout: 20_000 });

    // Une nouvelle authentification doit fonctionner après une déconnexion.
    await signIn(page, username, password);
    await expect(page.locator(".profile-summary")).toContainText(
      `Bienvenue, ${username}.`,
      { timeout: 30_000 },
    );
    await page.locator(".header-account").getByRole("button", {
      name: "Déconnexion",
    }).click();
    await expect(
      page.locator(".header-account").getByRole("button", {
        name: /Se connecter/,
      }),
    ).toBeVisible({ timeout: 20_000 });
  });

  test("un client peut retirer un article du panier", async ({ page }) => {
    const username = requiredEnvironment("E2E_CUSTOMER_USERNAME");
    const password = requiredEnvironment("E2E_CUSTOMER_PASSWORD");

    await signIn(page, username, password);

    const productCard = page.locator(".product-card").filter({
      hasText: "PME-DEMO-001",
    });
    const addButton = productCard.getByRole("button", {
      name: /Ajouter au panier/,
    });
    await expect(addButton).toBeEnabled();
    await addButton.click();

    const cartItem = page.locator("#panier .cart-item");
    await expect(cartItem).toHaveCount(1);
    await cartItem.getByRole("button", { name: "Retirer" }).click();
    await expect(cartItem).toHaveCount(0);
    await expect(page.locator("#panier [role='status']")).toContainText(
      "L'article a été retiré du panier.",
    );
  });

  test("un administrateur crée un produit, ajuste son stock puis le désactive", async ({
    page,
    request,
  }) => {
    const username = requiredEnvironment("E2E_ADMIN_USERNAME");
    const password = requiredEnvironment("E2E_ADMIN_PASSWORD");
    const sku = `PME-E2E-${randomBytes(4).toString("hex").toUpperCase()}`;
    const initialName = "Objet de test E2E";
    const updatedName = "Objet de test E2E désactivé";

    await signIn(page, username, password);

    await expect(
      page.getByRole("link", { name: "Administration" }),
    ).toBeVisible();
    await expect(
      page.getByRole("heading", { name: /Les coulisses/ }),
    ).toBeVisible();

    const productForm = page.locator(".admin-product-form");
    await productForm.getByLabel("SKU").fill(sku);
    await productForm.getByLabel("Nom du produit").fill(initialName);
    await productForm.getByLabel("Description").fill(
      "Produit créé par le test navigateur automatisé.",
    );
    await productForm.getByLabel("Prix").fill("12.50");
    await productForm.getByLabel("Devise (ISO)").fill("EUR");
    await productForm.getByRole("button", {
      name: "Créer le produit",
    }).click();

    await expect(page.locator(".admin-feedback")).toContainText(
      "Le produit a été créé.",
      { timeout: 20_000 },
    );

    const stockRow = page.locator(".admin-stock-table tbody tr").filter({
      hasText: sku,
    });
    await expect(stockRow).toBeVisible({ timeout: 20_000 });
    await stockRow.getByRole("button", { name: "Ajuster" }).click();

    await page.getByLabel("Variation entière (+ / −)").fill("3");
    await page.getByLabel("Motif obligatoire").fill("Réception E2E");
    await page.getByRole("button", {
      name: "Valider le mouvement",
    }).click();

    await expect(page.locator(".admin-feedback")).toContainText(
      "3 unité(s) ajoutée(s) au stock.",
      { timeout: 20_000 },
    );
    await expect(stockRow.locator(".admin-quantity")).toHaveText("3");
    await expect(page.locator(".admin-movement-table")).toContainText(
      "Réception E2E",
    );

    const productRow = page.locator(".admin-card").first()
      .locator("tbody tr")
      .filter({ hasText: sku });
    await expect(productRow).toBeVisible();
    await productRow.getByRole("button", { name: "Modifier" }).click();

    await page.getByLabel("Nom du produit").fill(updatedName);
    await page.getByLabel("Produit visible dans le catalogue public").uncheck();
    await page.getByRole("button", {
      name: "Enregistrer les modifications",
    }).click();

    const updatedProductRow = page.locator(".admin-card").first()
      .locator("tbody tr")
      .filter({ hasText: sku });
    await expect(updatedProductRow).toContainText(updatedName);
    await expect(updatedProductRow).toContainText("Inactif");

    const publicResponse = await request.get(
      `${API_URL}/products?limit=100`,
    );
    expect(publicResponse.ok()).toBeTruthy();
    const publicProducts = await publicResponse.json();
    expect(publicProducts.some((product) => product.sku === sku)).toBe(false);
  });

  test("la boutique reste utilisable sur mobile et au clavier", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/");

    await expect(
      page.getByRole("heading", { name: /À découvrir/ }),
    ).toBeVisible();
    await expect(page.locator(".product-card")).toHaveCount(6);
    await expect(page.locator(".product-grid")).toContainText("L'Atlas des passages oubliés");

    await page.keyboard.press("Tab");
    await expect(page.locator(".site-header .brand")).toBeFocused();

    const search = page.getByRole("searchbox");
    await search.focus();
    await search.fill("PME-DEMO-001");
    await expect(page.locator(".product-card")).toHaveCount(1);
  });

  test("respecte prefers-reduced-motion en suspendant la boucle d'animation 3D", async ({
    page,
  }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.addInitScript(() => {
      window.__pmeAnimationFrameRequests = 0;
      const originalRequestAnimationFrame =
        window.requestAnimationFrame.bind(window);
      window.requestAnimationFrame = (callback) => {
        window.__pmeAnimationFrameRequests += 1;
        return originalRequestAnimationFrame(callback);
      };
    });

    await page.goto("/");
    await expect.poll(() =>
      page.evaluate(() => window.matchMedia(
        "(prefers-reduced-motion: reduce)",
      ).matches),
    ).toBe(true);

    const canvas = page.locator(".hero-3d-stage canvas");
    await page.waitForTimeout(500);

    if (await canvas.count() === 0) {
      test.skip(true, "WebGL indisponible dans cet environnement CI.");
    }

    expect(
      await page.evaluate(() => window.__pmeAnimationFrameRequests),
    ).toBe(0);
  });

  test("la scène d'accueil conserve son illustration lorsque WebGL est indisponible", async ({
    page,
  }) => {
    await page.addInitScript(() => {
      const originalGetContext = HTMLCanvasElement.prototype.getContext;
      HTMLCanvasElement.prototype.getContext = function (type, ...args) {
        if (["webgl", "webgl2", "experimental-webgl"].includes(type)) {
          return null;
        }
        return originalGetContext.call(this, type, ...args);
      };
    });

    await page.goto("/");
    await expect(page.locator(".hero-static-art")).toBeVisible();
    await expect(page.locator(".hero-3d-stage")).toHaveAttribute(
      "data-failed",
      "true",
      { timeout: 15_000 },
    );
  });

});
