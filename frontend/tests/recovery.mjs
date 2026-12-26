/** Exercise admission races and rejected submissions using real browser storage. */
import assert from "node:assert/strict";
import { once } from "node:events";
import { mkdtemp, readFile, writeFile } from "node:fs/promises";
import { createServer } from "node:http";
import { fileURLToPath } from "node:url";
import puppeteer from "puppeteer-core";

const dist = new URL("../dist/", import.meta.url);
const root = new URL("../../", import.meta.url);
const { relativePath } = JSON.parse(await readFile(new URL(".runtime/browser.json", root), "utf8"));
const evidence = await mkdtemp("/tmp/opencode/pi-recovery-");
const log = [];
const result = { command: "node frontend/tests/recovery.mjs", started: new Date().toISOString(), status: "running" };
let phase = "startup";
let opened = 0;
const trace = (event, detail) => log.push({ time: new Date().toISOString(), phase, event, detail });
console.log(`Recovery E2E evidence: ${evidence}`);
const idea = { id: crypto.randomUUID(), generation_id: crypto.randomUUID(), mode: "carousel",
  title: "Тест редакции", description: "Описание", revision: 1, status: "ready", slot: 1, error: "", steps: ["Карточка"], batches: [] };
const generations = new Map();
const posts = [];
let behavior = "accept";
let detailOffline = false;
let runtime = { pi: "unknown", codex: "unknown" };
const server = createServer((req, res) => {
  res.on("close", () => trace("HTTP", [req.method, req.url, res.writableFinished ? res.statusCode : "closed before response"]));
  void handle(req, res).catch((error) => {
    trace("server error", String(error));
    if (!res.headersSent) res.writeHead(500);
    res.end();
  });
});
async function handle(req, res) {
  const url = new URL(req.url, "http://localhost");
  const json = (body, status = 200) => res.writeHead(status, { "Content-Type": "application/json" }).end(JSON.stringify(body));
  if (!url.pathname.startsWith("/api/v1/")) {
    const name = url.pathname === "/" ? "index.html" : url.pathname.slice(1);
    if (!/^(index\.html|assets\/[\w.-]+)$/u.test(name)) return res.writeHead(404).end();
    const mime = name.endsWith(".js") ? "application/javascript" : name.endsWith(".css") ? "text/css" : "text/html";
    const bytes = await readFile(new URL(name, dist));
    return res.writeHead(200, { "Content-Type": mime }).end(bytes);
  }
  const [, , , kind, id, action] = url.pathname.split("/");
  if (req.method === "GET") {
    if (kind === "runtime") return json(runtime);
    if (kind === "codex-models") return json({
      default: { model: "gpt-6.3-astra", thinking: "high" }, models: { "gpt-6.3-astra": ["high"] },
    });
    if (kind === "ideas" && id === idea.id) return json(idea);
    if (kind === "generations" && !id) return json([...generations.values()]);
    if (kind === "generations" && generations.has(id)) return detailOffline ? json({}, 503) : json(generations.get(id));
    return json({}, 404);
  }
  const chunks = [];
  for await (const chunk of req) chunks.push(chunk);
  const body = JSON.parse(Buffer.concat(chunks).toString());
  posts.push(body);
  if (behavior === "drop") return res.destroy();
  if (behavior === "reject") return json({ detail: "Исправьте бриф" }, 422);
  if (kind === "ideas" && action === "batches") {
    if (behavior === "conflict") { idea.revision += 1; return json({ detail: "Редакция изменилась" }, 409); }
    idea.batches.push({ ...body, revision: body.expected_revision, creatives: [] });
  } else if (kind === "generations") {
    generations.set(body.id, { ...body, created: Date.now() / 1000, status: "ready", attachments: [], ideas: [] });
  } else return json({}, 404);
  if (behavior === "loseAccepted") { detailOffline = true; return res.destroy(); }
  return json({ id: body.id }, 202);
}

await readFile(new URL("index.html", dist));
server.listen(0, "127.0.0.1");
await once(server, "listening");
const origin = `http://127.0.0.1:${server.address().port}`;
const browser = await puppeteer.launch({ executablePath: fileURLToPath(new URL(relativePath, root)), headless: true,
  args: ["--disable-dev-shm-usage", ...(process.getuid?.() === 0 || process.env.PI_TEST_NO_SANDBOX === "1" ? ["--no-sandbox"] : [])] });
const t = (id) => `[data-testid="${id}"]`;
const current = (page, id) => page.$eval(t(id), (el) => el.value);
const open = async (route) => {
  const page = await browser.newPage();
  const tab = ++opened;
  page.on("console", (message) => trace(`tab ${tab} console ${message.type()}`, message.text()));
  page.on("pageerror", (error) => trace(`tab ${tab} pageerror`, String(error)));
  page.on("requestfailed", (req) => trace(`tab ${tab} failed`, [req.url(), req.failure()?.errorText]));
  await page.goto(`${origin}/#${route}`, { waitUntil: "domcontentloaded" });
  return page;
};
const ready = (page, selector) => page.waitForFunction((s) => {
  const el = document.querySelector(s);
  return el && !el.disabled;
}, { polling: "mutation" }, selector);
const click = async (page, selector) => {
  await ready(page, selector);
  await page.$eval(selector, (el) => el.click());
};
const newForm = async (brief) => {
  const page = await open("/generations/new");
  await ready(page, t("brief-input"));
  await page.locator(t("brief-input")).fill(brief);
  return page;
};
const issue = (page, id) => click(page, t(id));
const pending = `${t("pending-command")} button`;
try {
  for (const kind of ["generate", "batch"]) {
    phase = `race ${kind}`;
    const batch = kind === "batch";
    // Prepare each form in the foreground. Only the two submissions must race.
    const form = () => batch ? open(`/ideas/${idea.id}`) : newForm("Общий бриф");
    const tabs = [await form(), await form()];
    const selector = t(batch ? "generate-batch" : "submit-generation");
    const before = posts.length;
    await Promise.all(tabs.map((p) => ready(p, selector)));
    await Promise.all(tabs.map((p) => click(p, selector)));
    await Promise.race(tabs.map((p) => p.waitForFunction(() => document.body.textContent.includes("В другой вкладке"), { polling: "mutation" })));
    assert.equal(posts.length, before + 1, `cross-tab ${kind} purchased twice`);
    if (batch) assert.equal(posts.at(-1).expected_revision, 1);
    await Promise.all(tabs.map((p) => p.close()));
  }

  phase = "recover accepted in new tab";
  behavior = "loseAccepted";
  let page = await newForm("Потерян принятый ответ");
  await issue(page, "submit-generation");
  await ready(page, pending);
  const acceptedId = posts.at(-1).id;
  const acceptedCount = posts.length;
  await page.close();
  detailOffline = false;
  page = await open("/generations/new");
  await page.waitForFunction((id) => location.hash === `#/generations/${id}`, {}, acceptedId);
  assert.equal(posts.length, acceptedCount);
  await page.close();

  phase = "correct definitive rejection in new tab";
  behavior = "drop";
  page = await newForm("Сохранить этот ввод");
  await issue(page, "submit-generation");
  await ready(page, pending);
  const original = posts.at(-1);
  await page.close();
  page = await open("/generations/new");
  await ready(page, pending);
  behavior = "reject";
  await click(page, pending);
  await page.waitForFunction((s) => document.querySelector(s)?.value === "Сохранить этот ввод", {}, t("brief-input"));
  await ready(page, t("submit-generation"));
  assert.deepEqual(posts.at(-1), original);
  assert.equal(await page.$(t("pending-command")), null);
  await page.locator(t("brief-input")).fill("Исправленный бриф");
  behavior = "accept";
  await issue(page, "submit-generation");
  await page.waitForSelector(t("generation-page"));
  assert.notEqual(posts.at(-1).id, original.id);
  await page.close();

  phase = "reject stale idea revision";
  page = await open(`/ideas/${idea.id}`);
  await ready(page, t("batch-note"));
  await page.click(".wb-order label:has(input[data-count=\"2\"]) span");
  assert.ok(await page.$eval(".wb-order input[data-count=\"2\"]", input => input.checked));
  await page.locator(t("batch-note")).fill("Сохранить замечание");
  const before = posts.length;
  behavior = "conflict";
  await issue(page, "generate-batch");
  await page.waitForFunction(() => document.body.textContent.includes("Редакция 2"));
  await ready(page, t("generate-batch"));
  assert.equal(await current(page, "batch-note"), "Сохранить замечание");
  assert.equal(posts.length, before + 1);
  assert.equal(posts.at(-1).expected_revision, 1);
  assert.equal(posts.at(-1).creative_count, 2);
  assert.ok(await page.$eval(".wb-order input[data-count=\"2\"]", input => input.checked));
  await page.close();

  phase = "uploads and login hints";
  runtime = { pi: "missing", codex: "missing" };
  page = await newForm("Невалидные файлы");
  await page.waitForSelector(t("pi-login-hint"));
  await page.waitForSelector(t("codex-login-hint"));
  assert.doesNotMatch(await page.$eval(t("runtime-notice"), el => el.textContent), /scripts\/|server-auth/);
  runtime = { pi: "unknown", codex: "unknown" };
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await page.waitForSelector(t("runtime-notice"), { hidden: true });
  const uploadCount = posts.length;
  await page.$eval(t("source-files"), (input) => {
    const dt = new DataTransfer();
    dt.items.add(new File(["x"], "first.txt"));
    input.files = dt.files;
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await page.waitForSelector(".wb-files");
  await page.$eval(t("source-files"), (input) => {
    const dt = new DataTransfer();
    for (let i = 0; i < 9; i++) dt.items.add(new File(["x"], `${i}.txt`));
    input.files = dt.files;
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await page.waitForSelector(t("continue-without-files"));
  assert.ok(await page.$eval(t("submit-generation"), (el) => el.disabled));
  assert.deepEqual(await page.$$eval(".wb-files bdi", nodes => nodes.map(node => node.textContent)), ["first.txt"]);
  await page.$eval(t("submit-generation"), (el) => el.form.requestSubmit());
  await page.$eval(t("source-files"), (input) => {
    const dt = new DataTransfer();
    dt.items.add(new File([new Uint8Array(32 * 1024 * 1024 + 1)], "large.bin"));
    input.files = dt.files;
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await page.waitForFunction(() => document.querySelector("[role=alert]")?.textContent.includes("32 МиБ"));
  assert.deepEqual(await page.$$eval(".wb-files bdi", nodes => nodes.map(node => node.textContent)), ["first.txt"]);
  await click(page, ".wb-files button");
  assert.equal(await page.$(".wb-files"), null);
  assert.match(await page.$eval(t("continue-without-files"), el => el.textContent), /без вложений/);
  assert.ok(await page.$eval(t("submit-generation"), (el) => el.disabled));
  await issue(page, "continue-without-files");
  await ready(page, t("submit-generation"));
  assert.equal(posts.length, uploadCount);
  result.status = "pass";
  console.log("OK: cross-tab fences, lost acceptance, 422 recovery, 409 revision, upload selection, login hints.");
} catch (error) {
  result.status = "failed";
  result.error = String(error.stack ?? error);
  for (const [i, page] of (await browser.pages()).entries()) {
    await page.evaluate(() => ({
      url: location.href, visibility: document.visibilityState, readyState: document.readyState,
      html: document.body.outerHTML, fields: Array.from(document.querySelectorAll("input,textarea,button")).map((e) => ({
        testId: e.dataset.testid, disabled: e.disabled, value: e.value,
      })),
    })).then((snapshot) => writeFile(`${evidence}/tab-${i}.json`, JSON.stringify(snapshot, null, 2)))
      .catch((failure) => trace("snapshot error", String(failure)));
  }
  throw error;
} finally {
  await browser.close();
  server.closeAllConnections();
  server.close();
  await writeFile(`${evidence}/report.json`, JSON.stringify({ ...result, phase, finished: new Date().toISOString(), posts, log }, null, 2));
}
