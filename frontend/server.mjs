import { createReadStream } from "node:fs";
import { stat } from "node:fs/promises";
import { createServer } from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";

const currentDirectory = path.dirname(fileURLToPath(import.meta.url));
const distDirectory = path.resolve(process.env.STATIC_DIR || path.join(currentDirectory, "dist"));
const host = process.env.HOST || "0.0.0.0";
const port = Number.parseInt(process.env.PORT || "5173", 10);

if (!Number.isInteger(port) || port < 1 || port > 65535) {
  throw new Error(`Invalid PORT value: ${process.env.PORT}`);
}

const contentTypes = new Map([
  [".html", "text/html; charset=utf-8"],
  [".js", "text/javascript; charset=utf-8"],
  [".mjs", "text/javascript; charset=utf-8"],
  [".css", "text/css; charset=utf-8"],
  [".json", "application/json; charset=utf-8"],
  [".svg", "image/svg+xml"],
  [".png", "image/png"],
  [".jpg", "image/jpeg"],
  [".jpeg", "image/jpeg"],
  [".webp", "image/webp"],
  [".gif", "image/gif"],
  [".ico", "image/x-icon"],
  [".woff", "font/woff"],
  [".woff2", "font/woff2"],
  [".ttf", "font/ttf"],
  [".txt", "text/plain; charset=utf-8"],
  [".xml", "application/xml; charset=utf-8"],
]);

const runtimeConfig = {
  keycloakUrl: (process.env.VITE_KEYCLOAK_URL || "http://localhost:8081").replace(/\/+$/, ""),
  frontendPublicUrl: (process.env.VITE_FRONTEND_PUBLIC_URL || "").replace(/\/+$/, ""),
  apiBaseUrl: (process.env.VITE_API_BASE_URL || "/api").replace(/\/+$/, ""),
};

function sendText(response, statusCode, message) {
  response.writeHead(statusCode, {
    "Content-Type": "text/plain; charset=utf-8",
    "Content-Length": Buffer.byteLength(message),
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
  });
  response.end(message);
}

function sendRuntimeConfig(request, response) {
  const serialized = JSON.stringify(runtimeConfig).replace(/[<>&\u2028\u2029]/g, (character) => ({
    "<": "\\u003c",
    ">": "\\u003e",
    "&": "\\u0026",
    "\u2028": "\\u2028",
    "\u2029": "\\u2029",
  })[character]);

  const body = `window.__PME_CONFIG__ = Object.freeze(${serialized});\n`;
  response.writeHead(200, {
    "Content-Type": "text/javascript; charset=utf-8",
    "Content-Length": Buffer.byteLength(body),
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
  });
  response.end(request.method === "HEAD" ? undefined : body);
}

async function resolveFile(requestPath, acceptsHtml) {
  let decodedPath;
  try {
    decodedPath = decodeURIComponent(requestPath);
  } catch {
    return null;
  }

  if (decodedPath.includes(String.fromCharCode(0)) || decodedPath.includes(String.fromCharCode(92))) return null;

  const relativePath = decodedPath.replace(/^\/+/, "") || "index.html";
  let candidate = path.resolve(distDirectory, relativePath);
  const relative = path.relative(distDirectory, candidate);
  if (relative === ".." || relative.startsWith(`..${path.sep}`) || path.isAbsolute(relative)) {
    return null;
  }

  try {
    let details = await stat(candidate);
    if (details.isDirectory()) {
      candidate = path.join(candidate, "index.html");
      details = await stat(candidate);
    }
    if (details.isFile()) return { filePath: candidate, details };
  } catch {
    // A client-side route falls back to index.html; missing assets remain 404.
  }

  if (acceptsHtml && !path.posix.extname(decodedPath)) {
    const indexPath = path.join(distDirectory, "index.html");
    try {
      const details = await stat(indexPath);
      if (details.isFile()) return { filePath: indexPath, details };
    } catch {
      return null;
    }
  }

  return null;
}

const server = createServer(async (request, response) => {
  if (request.method !== "GET" && request.method !== "HEAD") {
    response.setHeader("Allow", "GET, HEAD");
    sendText(response, 405, "Method Not Allowed");
    return;
  }

  let pathname;
  try {
    pathname = new URL(request.url || "/", "http://localhost").pathname;
  } catch {
    sendText(response, 400, "Bad Request");
    return;
  }

  if (pathname === "/healthz") {
    sendText(response, 200, "ok\n");
    return;
  }

  if (pathname === "/runtime-config.js") {
    sendRuntimeConfig(request, response);
    return;
  }

  const acceptsHtml = (request.headers.accept || "").includes("text/html");
  const resolved = await resolveFile(pathname, acceptsHtml);
  if (!resolved) {
    sendText(response, 404, "Not Found");
    return;
  }

  const extension = path.extname(resolved.filePath).toLowerCase();
  const isIndex = path.basename(resolved.filePath) === "index.html";
  const cacheControl = isIndex
    ? "no-cache"
    : pathname.startsWith("/assets/")
      ? "public, max-age=31536000, immutable"
      : "public, max-age=3600";

  response.writeHead(200, {
    "Content-Type": contentTypes.get(extension) || "application/octet-stream",
    "Content-Length": resolved.details.size,
    "Cache-Control": cacheControl,
    "X-Content-Type-Options": "nosniff",
  });

  if (request.method === "HEAD") {
    response.end();
    return;
  }

  const stream = createReadStream(resolved.filePath);
  stream.on("error", () => {
    if (!response.headersSent) sendText(response, 500, "Internal Server Error");
    else response.destroy();
  });
  stream.pipe(response);
});

server.listen(port, host, () => {
  process.stdout.write(`PME static frontend listening on ${host}:${port}\n`);
});
