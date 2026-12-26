/** Reproduce two editors using the same browser journal and independent intents. */
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, readFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { createInterface } from "node:readline";
import puppeteer from "puppeteer-core";

const temp = await mkdtemp(path.join(tmpdir(), "idea-"));
const evidence = process.env.PI_TEST_ARTIFACTS || temp;
await mkdir(evidence, {recursive: true});
console.log("Evidence:", evidence);
const root = path.join(temp, "fixture");
const server = spawn("python", ["-u", "tests/browser_workbench_server.py", root], {
  env: { ...process.env, PYTHONPATH: [process.cwd(), process.env.PYTHONPATH].filter(Boolean).join(path.delimiter),
    PI_LEGACY_READONLY: "1", PI_STUDIO_MIGRATIONS: "auto" },
  stdio: ["pipe", "pipe", "inherit"],
});
const lines = createInterface({ input: server.stdout });
const t = (id) => `[data-testid="${id}"]`;
const click = (p, id) => p.locator(t(id)).click();
const fill = (p, id, value) => p.locator(t(id)).fill(value);
const ready = (page, text) => page.waitForFunction(
  (s) => document.querySelector("h1")?.textContent.includes(s), {}, text,
);
const checks = [];
let browser;
try {
  const [line] = await Promise.race([once(lines, "line"), once(server, "exit").then(([code]) => {
    throw new Error(`Fixture stopped before startup: ${code}`);
  })]);
  const { origin, objects } = JSON.parse(line);
  assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/);
  const manifest = JSON.parse(await readFile(".runtime/browser.json", "utf8"));
  browser = await puppeteer.launch({
    executablePath: path.resolve(manifest.relativePath), headless: true,
    args: ["--disable-dev-shm-usage", ...(process.getuid?.() === 0 || process.env.PI_TEST_NO_SANDBOX === "1"
      ? ["--no-sandbox"] : [])],
  });
  console.log(await browser.version(), process.version, objects, process.cwd());
  const [a, b] = await Promise.all([browser.newPage(), browser.newPage()]);
  for (const [page, width] of [[a, 390], [b, 1440]]) {
    page.setDefaultTimeout(18000);
    await page.setViewport({ width, height: 900 });
    page.on("pageerror", console.error);
  }
  await a.bringToFront();
  await a.goto(`${origin}/#/generations/new`);
  await fill(a, "brief-input", "Проверка редакций");
  await a.locator(`form label:has(input[data-count="2"]) span`).click();
  await click(a, "submit-generation");
  await a.waitForFunction(() => document.querySelectorAll("a[data-testid=idea-row]").length === 2
    && document.body.innerText.includes("Готово 2 из 2"));
  const urls = await a.$$eval(t("idea-row"), (rows) => rows.map((r) => r.href));
  for (const [index, url] of urls.entries()) {
    const api = `${origin}/api/v1${new URL(url).hash.slice(1)}`;
    const read = () => fetch(api).then((r) => r.json());
    await Promise.all([a.goto(url), b.goto(url)]);
    await a.bringToFront();
    const [manual, auto] = index === 0 ? [a, b] : [b, a];
    await manual.bringToFront();
    await click(manual, "edit-idea");
    await fill(manual, "idea-title-input", "Ручной заголовок");
    await auto.bringToFront();
    await click(auto, "revise-idea");
    await fill(auto, "revision-note", "Новый финал");
    const marked = index === 0 ? "Новый финал" : "Ручной заголовок";
    await b.bringToFront();
    await click(b, index === 0 ? "submit-revision" : "save-idea");
    await a.bringToFront();
    // Let polling update the page behind the still-open form.
    await ready(a, marked);
    const before = await read();
    assert.equal(before.revision, 2);
    const response = a.waitForResponse((r) => r.url().startsWith(api) && ["PATCH", "POST"].includes(r.request().method()));
    await click(a, index === 0 ? "save-idea" : "submit-revision");
    const ack = await response;
    console.log("command", ack.url(), ack.request().postData(), ack.status(), await ack.text());
    if (ack.status() === 409) {
      await a.waitForSelector("[role=alert]");
      const field = index === 0 ? "idea-title-input" : "revision-note";
      assert.equal(await a.$eval(t(field), (e) => e.value), index === 0 ? "Ручной заголовок" : "Новый финал");
    } else {
      await a.waitForFunction(() => document.body.innerText.includes("Редакция 3"));
    }
    const after = await read();
    console.log(JSON.stringify({ before, after }));
    await a.screenshot({path: path.join(evidence, `editor${index}.png`), fullPage: true});
    checks.push([ack.status(), after.revision, before.description === after.description]);
  }
  // Forward a real request and lose only its response, then recover in another tab.
  await b.bringToFront();
  await b.goto(urls[0]);
  await b.reload();
  await click(b, "revise-idea");
  await fill(b, "revision-note", "Потерянный ответ");
  const cdp = await b.createCDPSession();
  await cdp.send("Fetch.enable", { patterns: [{urlPattern: "*/revisions", requestStage: "Response"}] });
  let lost;
  cdp.on("Fetch.requestPaused", async ({requestId, request, responseStatusCode}) => {
    lost = [request.postData, responseStatusCode];
    await cdp.send("Fetch.failRequest", {requestId, errorReason: "Failed"});
  });
  await click(b, "submit-revision");
  await b.waitForSelector(t("pending-command"));
  assert.equal(lost[1], 202);
  await b.close();
  await a.bringToFront();
  await a.goto(urls[0]);
  await a.reload();
  await ready(a, "Потерянный ответ");
  const replay = a.waitForResponse((r) => r.url().endsWith("/revisions"));
  await a.locator(`${t("pending-command")} button`).click();
  const repeated = await replay;
  assert.equal(repeated.request().postData(), lost[0]);
  assert.equal(repeated.status(), 202);
  await a.waitForSelector(t("pending-command"), { hidden: true });
  const jobs = (await readFile(`${root}/dispatch.jsonl`, "utf8")).trim().split("\n").map((line) => JSON.parse(line));
  assert.equal(jobs.filter((j) => j.kind === "revise_idea" && j.slot === 1).length, 2);
  console.log("lost/recovered 202", lost);
  console.log("dispatch", await readFile(`${root}/dispatch.jsonl`, "utf8"));
  execFileSync("python", ["-c", `import sqlite3, sys
db = sqlite3.connect(sys.argv[1])
print("revisions", db.execute("SELECT id, json_extract(state, '$.revisions') FROM wb_ideas").fetchall())`,
    path.join(root, "store/requests.sqlite")],
    {stdio: "inherit"});
  assert.deepEqual(checks, [[409, 2, true], [409, 2, true]]);
} finally {
  await browser?.close();
  server.stdin.end();
  lines.close();
}
