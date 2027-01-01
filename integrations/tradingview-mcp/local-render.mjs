// Entity: Trading
// Relationship: Adapts the pinned TradingView MCP chart runtime to render one isolated, local-only LiquidAIty chart context to PNG.

import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const { createRuntime } = await import("./dist/runtime.js");

const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const input = JSON.parse(Buffer.concat(chunks).toString("utf8"));

const inherited = [
  "PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LOCALAPPDATA",
  "USERPROFILE", "APPDATA", "HOME", "PROGRAMFILES", "PROGRAMFILES(X86)",
  "PROGRAMDATA", "COMSPEC",
];
const env = {};
for (const key of inherited) {
  const value = process.env[key];
  if (value !== undefined) env[key] = value;
}
Object.assign(env, {
  MARKET_CHART_PORT: "0",
  MARKET_CHART_DATA_ROOT: path.join(os.tmpdir(), "liquidaity-chart-data"),
  MARKET_CHART_SCREENSHOTS: "true",
  TRADINGVIEW_BROWSER_ENABLED: "false",
});

const runtime = await createRuntime({ env, cwd: here });
let browser;
try {
  runtime.store.setBars({
    bars: input.bars,
    symbol: input.symbol,
    interval: input.timeframe,
    source: input.source,
  });
  if (input.theme) runtime.store.setView({ theme: input.theme });
  runtime.store.applyOverlayBundle({
    replace: true,
    indicators: [],
    levels: input.levels ?? [],
    customSeries: input.customSeries ?? [],
    zones: input.zones ?? [],
    markers: input.markers ?? [],
  });

  const api = await runtime.api.ensure();
  const { chromium } = await import("playwright");
  browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({
    viewport: { width: input.width, height: input.height },
    deviceScaleFactor: 1,
  });
  const origin = new URL(api.url).origin;
  await page.route("**/*", async (route) => {
    const requestUrl = new URL(route.request().url());
    if (requestUrl.pathname === "/api/chart/analysis") {
      await route.fulfill({
        status: 404,
        contentType: "application/json",
        body: '{"error":"render-only"}',
      });
      return;
    }
    if (requestUrl.origin === origin || requestUrl.protocol === "data:") {
      await route.continue();
    } else {
      await route.abort("blockedbyclient");
    }
  });
  await page.goto(api.url, { waitUntil: "domcontentloaded", timeout: 20_000 });
  await page.locator('body[data-ready="true"]').waitFor({ state: "attached", timeout: 20_000 });
  await page.evaluate(() => {
    for (const selector of [".topbar", ".inspector", ".footer", ".chart-note"]) {
      document.querySelectorAll(selector).forEach((node) => node.remove());
    }
    const shell = document.querySelector(".app-shell");
    if (shell) shell.style.gridTemplateRows = "1fr";
    const workspace = document.querySelector(".workspace");
    if (workspace) workspace.style.gridTemplateColumns = "minmax(0,1fr)";
  });
  await page.waitForTimeout(150);
  const png = await page.screenshot({ type: "png", fullPage: false, animations: "disabled" });
  await fs.promises.mkdir(path.dirname(input.outputPath), { recursive: true });
  await fs.promises.writeFile(input.outputPath, png);
  console.log(JSON.stringify({ ok: true, bytes: png.length, width: input.width, height: input.height }));
} catch (error) {
  console.error(JSON.stringify({
    ok: false,
    error: error instanceof Error ? error.message : String(error),
  }));
  process.exitCode = 1;
} finally {
  if (browser) await browser.close();
  await runtime.close();
}
