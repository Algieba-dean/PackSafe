/**
 * Lightweight Playwright + @axe-core/playwright check for desktop (1280x800)
 * and mobile (390x844) viewports:
 * - Zero console.error / pageerror
 * - Zero blocking (critical/serious) axe-core accessibility violations
 * - .skip-link and #main-content landmarks present
 * - No horizontal overflow on mobile 390x844
 * - Deep links (?act=2, ?preset=rule_tiers) hydrate cleanly
 */
import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
import AxeBuilder from "@axe-core/playwright";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "..");

const MIME_TYPES = {
  ".html": "text/html; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".mjs": "application/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".wasm": "application/wasm",
  ".rl": "application/octet-stream",
  ".cypher": "text/plain; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".woff2": "font/woff2",
};

function startStaticServer() {
  const server = http.createServer((req, res) => {
    const reqUrl = new URL(req.url || "/", "http://127.0.0.1");
    let relPath = decodeURIComponent(reqUrl.pathname);
    if (relPath.endsWith("/")) {
      relPath += "index.html";
    }
    const safePath = path.normalize(relPath).replace(/^(\.\.(\/|\\|$))+/, "");
    const absPath = path.join(REPO_ROOT, safePath);

    if (!absPath.startsWith(REPO_ROOT) || !fs.existsSync(absPath) || fs.statSync(absPath).isDirectory()) {
      res.writeHead(404, { "Content-Type": "text/plain" });
      res.end("Not found");
      return;
    }

    const ext = path.extname(absPath).toLowerCase();
    res.writeHead(200, { "Content-Type": MIME_TYPES[ext] || "application/octet-stream" });
    fs.createReadStream(absPath).pipe(res);
  });

  return new Promise((resolve) => {
    server.listen(0, "127.0.0.1", () => {
      const addr = server.address();
      resolve({ server, baseUrl: `http://127.0.0.1:${addr.port}` });
    });
  });
}

async function checkViewport(browser, baseUrl, { name, viewport, urlPath }) {
  const context = await browser.newContext({ viewport });
  const page = await context.newPage();
  const consoleErrors = [];
  const pageErrors = [];

  page.on("console", (msg) => {
    if (msg.type() === "error") {
      consoleErrors.push(msg.text());
    }
  });
  page.on("pageerror", (err) => {
    pageErrors.push(err.message || String(err));
  });

  await page.goto(`${baseUrl}${urlPath}`, { waitUntil: "networkidle" });
  await page.waitForFunction(() => {
    const el = document.getElementById("stat-nodes");
    return el && /^\d+$/.test(el.textContent.trim()) && Number(el.textContent.trim()) > 0;
  }, null, { timeout: 20000 });

  const layoutCheck = await page.evaluate(() => {
    const skip = document.querySelector("a.skip-link");
    const main = document.getElementById("main-content");
    return {
      hasSkipLink: Boolean(skip && skip.getAttribute("href") === "#main-content"),
      hasMainContent: Boolean(main),
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth: window.innerWidth,
    };
  });

  if (!layoutCheck.hasSkipLink) {
    throw new Error(`[${name}] Missing .skip-link[href="#main-content"]`);
  }
  if (!layoutCheck.hasMainContent) {
    throw new Error(`[${name}] Missing #main-content`);
  }
  if (layoutCheck.scrollWidth > layoutCheck.innerWidth) {
    throw new Error(
      `[${name}] Horizontal overflow detected: scrollWidth=${layoutCheck.scrollWidth} > innerWidth=${layoutCheck.innerWidth}`
    );
  }

  const axeResults = await new AxeBuilder({ page }).analyze();
  const blocking = axeResults.violations.filter((v) => v.impact === "critical" || v.impact === "serious");

  await context.close();

  if (consoleErrors.length > 0 || pageErrors.length > 0) {
    throw new Error(
      `[${name}] Runtime errors: consoleErrors=${JSON.stringify(consoleErrors)} pageErrors=${JSON.stringify(pageErrors)}`
    );
  }
  if (blocking.length > 0) {
    const summary = blocking.map((v) => `${v.id} (${v.impact}): ${v.help} [${v.nodes.length} nodes]`);
    throw new Error(`[${name}] Blocking a11y violations:\n${summary.join("\n")}`);
  }

  return {
    name,
    viewport,
    urlPath,
    consoleErrors: 0,
    pageErrors: 0,
    blockingViolations: 0,
    totalViolations: axeResults.violations.length,
    scrollWidth: layoutCheck.scrollWidth,
    innerWidth: layoutCheck.innerWidth,
  };
}

async function main() {
  const { server, baseUrl } = await startStaticServer();
  let browser;
  try {
    browser = await chromium.launch({ headless: true });
    const checks = [
      { name: "desktop-home", viewport: { width: 1280, height: 800 }, urlPath: "/web/" },
      { name: "desktop-act2", viewport: { width: 1280, height: 800 }, urlPath: "/web/?act=2" },
      { name: "desktop-preset", viewport: { width: 1280, height: 800 }, urlPath: "/web/?preset=rule_tiers" },
      { name: "mobile-390x844", viewport: { width: 390, height: 844 }, urlPath: "/web/" },
    ];
    const results = [];
    for (const c of checks) {
      results.push(await checkViewport(browser, baseUrl, c));
    }
    console.log(JSON.stringify({ ok: true, results }, null, 2));
  } finally {
    if (browser) await browser.close();
    server.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
