import { randomBytes } from "node:crypto";

const KEYCLOAK_PUBLIC_URL = (
  process.env.KEYCLOAK_PUBLIC_URL || "http://localhost:8081"
).replace(/\/$/, "");
const KEYCLOAK_ADMIN_API_URL = (
  process.env.KEYCLOAK_ADMIN_API_URL || KEYCLOAK_PUBLIC_URL
).replace(/\/$/, "");
const REALM = "pme";
const FRONTEND_PUBLIC_URL = process.env.FRONTEND_PUBLIC_URL || "http://localhost:5173";
const E2E_BASE_URL = process.env.E2E_BASE_URL || FRONTEND_PUBLIC_URL;

function assertFrontendOriginMatchesBrowser() {
  const configuredOrigin = new URL(FRONTEND_PUBLIC_URL).origin;
  const browserOrigin = new URL(E2E_BASE_URL).origin;
  if (browserOrigin !== configuredOrigin) {
    throw new Error(
      `L'origine Playwright (${browserOrigin}) doit correspondre à FRONTEND_PUBLIC_URL (${configuredOrigin}) : le redirection OAuth doit rester same-origin.`,
    );
  }
}

function requiredEnvironment(name) {
  const value = process.env[name];
  if (!value) {
    throw new Error(`La variable d'environnement ${name} est obligatoire pour les tests E2E.`);
  }
  return value;
}

async function verifyFrontendEntryPoint() {
  const response = await fetch(new URL("/", FRONTEND_PUBLIC_URL), {
    signal: AbortSignal.timeout(10_000),
  });
  if (!response.ok) {
    throw new Error(
      `La page d'accueil frontend est inaccessible (HTTP ${response.status}).`,
    );
  }
  const contentType = response.headers.get("content-type") || "";
  const html = await response.text();
  if (!contentType.includes("text/html") || !html.includes('<div id="root"></div>')) {
    throw new Error(
      "Le port frontend ne sert pas le document React attendu (possible page d'authentification du tunnel).",
    );
  }
  console.log("Document React servi correctement sur l'origine de la boutique.");
}

async function waitForKeycloak() {
  const discoveryUrl = `${KEYCLOAK_PUBLIC_URL}/realms/${REALM}/.well-known/openid-configuration`;

  for (let attempt = 0; attempt < 30; attempt += 1) {
    try {
      const response = await fetch(discoveryUrl, {
        signal: AbortSignal.timeout(5_000),
      });
      if (response.ok) return;
    } catch {
      // Keycloak peut être encore en cours de démarrage.
    }
    await new Promise((resolve) => setTimeout(resolve, 2_000));
  }

  throw new Error("Keycloak n'est pas disponible pour les tests navigateur.");
}

async function getAdminToken() {
  const form = new URLSearchParams({
    grant_type: "password",
    client_id: "admin-cli",
    username: requiredEnvironment("KEYCLOAK_ADMIN_USERNAME"),
    password: requiredEnvironment("KEYCLOAK_ADMIN_PASSWORD"),
  });

  const response = await fetch(
    `${KEYCLOAK_ADMIN_API_URL}/realms/master/protocol/openid-connect/token`,
    {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: form,
      signal: AbortSignal.timeout(10_000),
    },
  );

  if (!response.ok) {
    throw new Error(`Impossible d'obtenir le jeton d'administration Keycloak (HTTP ${response.status}).`);
  }

  const payload = await response.json();
  if (typeof payload.access_token !== "string" || !payload.access_token) {
    throw new Error("Keycloak n'a pas retourné de jeton d'administration.");
  }
  return payload.access_token;
}

async function adminRequest(token, path, { method = "GET", body } = {}) {
  const response = await fetch(
    `${KEYCLOAK_ADMIN_API_URL}/admin/realms/${REALM}/${path.replace(/^\//, "")}`,
    {
      method,
      headers: {
        Authorization: `Bearer ${token}`,
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      signal: AbortSignal.timeout(10_000),
    },
  );

  if (!response.ok) {
    throw new Error(
      `Opération d'administration Keycloak refusée (HTTP ${response.status}) pour ${method} ${path}.`,
    );
  }
  return response;
}

async function createTestUser(token, roleName, suffix, createdUsers) {
  const username = `pme-e2e-${roleName}-${suffix}`;
  const password = randomBytes(32).toString("base64url");
  const userResponse = await adminRequest(token, "users", {
    method: "POST",
    body: {
      username,
      firstName: "PME",
      lastName: "E2E",
      email: `${username}@example.test`,
      emailVerified: true,
      enabled: true,
      requiredActions: [],
    },
  });

  const location = userResponse.headers.get("location");
  if (!location) {
    throw new Error("Keycloak n'a pas fourni l'identifiant du compte E2E.");
  }
  const userId = new URL(location, KEYCLOAK_ADMIN_API_URL).pathname
    .split("/")
    .filter(Boolean)
    .at(-1);
  if (!userId) {
    throw new Error("L'identifiant du compte E2E est invalide.");
  }

  const createdUser = { id: userId, username, password };
  createdUsers.push(createdUser);

  await adminRequest(token, `users/${userId}/reset-password`, {
    method: "PUT",
    body: { type: "password", value: password, temporary: false },
  });

  const roleResponse = await adminRequest(
    token,
    `roles/${encodeURIComponent(roleName)}`,
  );
  const role = await roleResponse.json();
  await adminRequest(token, `users/${userId}/role-mappings/realm`, {
    method: "POST",
    body: [{ id: role.id, name: role.name }],
  });

  return createdUser;
}

async function deleteTestUsers(users) {
  if (users.length === 0) return;

  const token = await getAdminToken();
  const failures = [];

  for (const user of users) {
    try {
      const response = await fetch(
        `${KEYCLOAK_ADMIN_API_URL}/admin/realms/${REALM}/users/${user.id}`,
        {
          method: "DELETE",
          headers: { Authorization: `Bearer ${token}` },
          signal: AbortSignal.timeout(10_000),
        },
      );
      if (response.status !== 204 && response.status !== 404) {
        failures.push(`${user.username} (HTTP ${response.status})`);
      }
    } catch {
      failures.push(user.username);
    }
  }

  if (failures.length > 0) {
    throw new Error(
      `Certains comptes temporaires E2E n'ont pas pu être supprimés : ${failures.join(", ")}.`,
    );
  }
}

export default async function globalSetup() {
  assertFrontendOriginMatchesBrowser();
  await verifyFrontendEntryPoint();
  await waitForKeycloak();

  const token = await getAdminToken();
  const suffix = randomBytes(6).toString("hex");
  const users = [];

  try {
    const customer = await createTestUser(token, "customer", suffix, users);
    const admin = await createTestUser(token, "admin", suffix, users);

    process.env.E2E_CUSTOMER_USERNAME = customer.username;
    process.env.E2E_CUSTOMER_PASSWORD = customer.password;
    process.env.E2E_ADMIN_USERNAME = admin.username;
    process.env.E2E_ADMIN_PASSWORD = admin.password;
  } catch (error) {
    await deleteTestUsers(users);
    throw error;
  }

  console.log("Comptes Keycloak E2E éphémères créés (customer et admin).");

  return async () => {
    await deleteTestUsers(users);
    delete process.env.E2E_CUSTOMER_USERNAME;
    delete process.env.E2E_CUSTOMER_PASSWORD;
    delete process.env.E2E_ADMIN_USERNAME;
    delete process.env.E2E_ADMIN_PASSWORD;
    console.log("Comptes Keycloak E2E éphémères supprimés.");
  };
}
