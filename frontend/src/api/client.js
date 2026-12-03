const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || "/api").replace(/\/$/, "");

async function readError(response) {
  try {
    const payload = await response.json();
    if (typeof payload.detail === "string") return payload.detail;
  } catch {
    // La réponse peut ne pas contenir de JSON.
  }
  return "Le service ne peut pas répondre pour le moment.";
}

async function requestJson(path, token) {
  const headers = new Headers({ Accept: "application/json" });
  if (token) headers.set("Authorization", "Bearer " + token);

  const response = await fetch(API_BASE_URL + path, {
    method: "GET",
    headers,
    credentials: "same-origin",
  });

  if (!response.ok) throw new Error(await readError(response));
  return response.json();
}

export function getPublicJson(path) {
  return requestJson(path, null);
}

export function getProtectedJson(path, token) {
  if (!token) throw new Error("Une session authentifiée est nécessaire.");
  return requestJson(path, token);
}
