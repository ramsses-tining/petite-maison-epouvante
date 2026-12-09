const runtimeConfig = typeof window !== "undefined" ? window.__PME_CONFIG__ || {} : {};
const API_BASE_URL = (
  runtimeConfig.apiBaseUrl ||
  import.meta.env.VITE_API_BASE_URL ||
  "/api"
).replace(/\/$/, "");

async function readError(response) {
  try {
    const payload = await response.json();
    if (typeof payload.detail === "string") return payload.detail;
    if (Array.isArray(payload.detail)) {
      return payload.detail
        .map((item) => item.msg || "Donnée invalide")
        .join(" ");
    }
  } catch {
    // La réponse peut ne pas contenir de JSON.
  }
  return "Le service ne peut pas répondre pour le moment.";
}

async function requestJson(path, token, options = {}) {
  const headers = new Headers({ Accept: "application/json" });
  if (token) headers.set("Authorization", "Bearer " + token);

  const request = {
    method: options.method || "GET",
    headers,
    credentials: "same-origin",
  };

  if (options.body !== undefined) {
    headers.set("Content-Type", "application/json");
    request.body = JSON.stringify(options.body);
  }

  let response;
  try {
    response = await fetch(API_BASE_URL + path, request);
  } catch {
    throw new Error("L'API est momentanément inaccessible. Réessaie dans quelques instants.");
  }

  if (!response.ok) throw new Error(await readError(response));
  if (response.status === 204) return null;
  return response.json();
}

export function getPublicJson(path) {
  return requestJson(path, null);
}

export function getProtectedJson(path, token) {
  if (!token) throw new Error("Une session authentifiée est nécessaire.");
  return requestJson(path, token);
}

export function postProtectedJson(path, token, body) {
  if (!token) throw new Error("Une session authentifiée est nécessaire.");
  return requestJson(path, token, { method: "POST", body });
}

export function putProtectedJson(path, token, body) {
  if (!token) throw new Error("Une session authentifiée est nécessaire.");
  return requestJson(path, token, { method: "PUT", body });
}
