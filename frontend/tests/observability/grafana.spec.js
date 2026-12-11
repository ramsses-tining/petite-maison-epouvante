import { readFile } from "node:fs/promises";
import assert from "node:assert/strict";
import { expect, test } from "@playwright/test";

const GRAFANA_URL = (process.env.GRAFANA_URL || "http://127.0.0.1:3000").replace(/\/$/, "");
const PROMETHEUS_URL = (process.env.PROMETHEUS_URL || "http://127.0.0.1:9090").replace(/\/$/, "");
const GRAFANA_USERNAME = process.env.GRAFANA_ADMIN_USERNAME || "admin";
const GRAFANA_PASSWORD = process.env.GRAFANA_ADMIN_PASSWORD || "";

const DASHBOARDS = [
  { uid: "pme-overview", title: "PME - Vue générale", file: "pme-overview.json" },
  { uid: "pme-security-auth", title: "PME - Sécurité & authentification", file: "pme-security-auth.json" },
  { uid: "pme-kafka-outbox", title: "PME - Kafka & Outbox", file: "pme-kafka-outbox.json" },
  { uid: "pme-infrastructure", title: "PME - Infrastructure & base de données", file: "pme-infrastructure.json" },
];

async function scrollPanelTitleIntoView(page, title) {
  const panelTitle = page.getByText(title, { exact: true }).first();

  for (let attempt = 0; attempt < 5; attempt += 1) {
    try {
      await panelTitle.scrollIntoViewIfNeeded({ timeout: 5_000 });
      await expect(panelTitle).toBeVisible({ timeout: 5_000 });
      return;
    } catch (error) {
      const wasDetached = error instanceof Error
        && error.message.includes("Element is not attached to the DOM");
      if (!wasDetached || attempt === 4) throw error;
      await page.waitForTimeout(150);
    }
  }
}

function numericPointCount(result) {
  let total = 0;
  for (const frame of result.frames || []) {
    const fields = frame.schema?.fields || [];
    const values = frame.data?.values || [];
    fields.forEach((field, index) => {
      if (field.type !== "number" || !Array.isArray(values[index])) return;
      total += values[index].filter((value) => (
        value !== null && value !== undefined && Number.isFinite(Number(value))
      )).length;
    });
  }
  return total;
}

async function waitForPrometheusMetric(expression, minimum = 1, timeoutMs = 90_000) {
  const deadline = Date.now() + timeoutMs;
  let observed = 0;
  let lastError = "aucune réponse";
  while (Date.now() < deadline) {
    try {
      const url = new URL("/api/v1/query", PROMETHEUS_URL);
      url.searchParams.set("query", expression);
      const response = await fetch(url, { signal: AbortSignal.timeout(5_000) });
      if (!response.ok) lastError = `HTTP ${response.status}`;
      else {
        const payload = await response.json();
        if (payload.status !== "success") lastError = "Prometheus n'a pas répondu success";
        else {
          observed = (payload.data?.result || []).reduce((sum, row) => {
            const value = Number(row.value?.[1]);
            return Number.isFinite(value) ? sum + value : sum;
          }, 0);
          if (observed >= minimum) return observed;
          lastError = `valeur observée ${observed}`;
        }
      }
    } catch (error) {
      lastError = error instanceof Error ? error.message : String(error);
    }
    await new Promise((resolve) => setTimeout(resolve, 2_000));
  }
  throw new Error(`Métrique Prometheus absente : ${expression}; minimum=${minimum}; dernière observation=${lastError}.`);
}

test("les quatre dashboards rendent leurs panneaux et leurs données dans Chromium", async ({ page }) => {
  assert.ok(GRAFANA_PASSWORD, "GRAFANA_ADMIN_PASSWORD doit être renseigné pour tester l'interface Grafana.");

  const keycloakFailures = await waitForPrometheusMetric(
    'sum(keycloak_user_events_total{job="keycloak",realm="pme",event="login",error!=""})', 1,
  );
  const apiDenials = await waitForPrometheusMetric(
    'sum(http_requests_total{job="fastapi",status="401"})', 1,
  );
  console.log(`Scénarios observés : Keycloak LOGIN_ERROR=${keycloakFailures}, FastAPI HTTP 401=${apiDenials}.`);

  await page.goto("/login");
  await page.locator('input[name="user"]').fill(GRAFANA_USERNAME);
  await page.locator('input[name="password"]').fill(GRAFANA_PASSWORD);
  await Promise.all([
    page.waitForURL((url) => url.pathname !== "/login", { timeout: 30_000 }),
    page.getByRole("button", { name: /log in/i }).click(),
  ]);
  await expect.poll(async () => {
    const response = await page.request.get("/api/dashboards/uid/pme-overview");
    return response.status();
  }, { timeout: 20_000 }).toBe(200);

  for (const definition of DASHBOARDS) {
    const dashboard = JSON.parse(await readFile(
      new URL(`../../../infra/observability/grafana/dashboards/${definition.file}`, import.meta.url),
      "utf8",
    ));
    expect(dashboard.uid).toBe(definition.uid);
    expect(dashboard.title).toBe(definition.title);
    const panels = dashboard.panels || [];
    const expectedQueries = panels
      .filter((panel) => panel.type !== "text")
      .reduce((sum, panel) => sum + (panel.targets || []).filter((target) => target.expr?.trim()).length, 0);
    expect(expectedQueries).toBeGreaterThan(0);

    const dashboardResponse = await page.request.get(`/api/dashboards/uid/${definition.uid}`);
    expect(dashboardResponse.status()).toBe(200);
    const dashboardMetadata = await dashboardResponse.json();
    const dashboardPath = dashboardMetadata.meta?.url;
    expect(dashboardPath).toMatch(new RegExp(`^/d/${definition.uid}/`));

    const batches = [];
    const onResponse = (response) => {
      const request = response.request();
      const pathname = new URL(response.url()).pathname;
      if (request.method() !== "POST" || !pathname.endsWith("/api/ds/query")) return;
      batches.push((async () => {
        let payload = null;
        try { payload = await response.json(); } catch { /* validé après capture */ }
        return { status: response.status(), payload };
      })());
    };
    page.on("response", onResponse);
    try {
      await page.goto(`${dashboardPath}?orgId=1&from=now-6h&to=now`);
      await expect(page.getByText(definition.title, { exact: true }).first()).toBeVisible();
      for (const panel of panels) {
        // Grafana monte/démonte les panneaux à la demande pendant le défilement.
        // On ne retente que cette course DOM ; les erreurs de données restent bloquantes.
        await scrollPanelTitleIntoView(page, panel.title);
      }
      await expect.poll(async () => {
        const captured = await Promise.all(batches);
        return captured.reduce((sum, batch) => sum + Object.keys(batch.payload?.results || {}).length, 0);
      }, { timeout: 45_000 }).toBeGreaterThanOrEqual(expectedQueries);

      const captured = await Promise.all(batches);
      let validatedQueries = 0;
      for (const batch of captured) {
        expect(batch.status, `HTTP de /api/ds/query pour ${definition.uid}`).toBe(200);
        expect(batch.payload?.results, `Corps Grafana absent pour ${definition.uid}`).toBeTruthy();
        for (const [refId, result] of Object.entries(batch.payload.results)) {
          expect(result.status, `${definition.uid} / ${refId}: statut requête`).toBe(200);
          expect(result.error, `${definition.uid} / ${refId}: erreur Prometheus`).toBeFalsy();
          expect(numericPointCount(result), `${definition.uid} / ${refId}: aucun point numérique`).toBeGreaterThan(0);
          validatedQueries += 1;
        }
      }
      expect(validatedQueries).toBeGreaterThanOrEqual(expectedQueries);
      await expect(page.getByText("No data", { exact: true })).toHaveCount(0);
      console.log(`Dashboard ${definition.uid}: ${panels.length} panneaux visibles, ${validatedQueries} requêtes numériques rendues.`);
    } finally { page.off("response", onResponse); }
  }
});
