/** Exercise the real compiled composer with isolated, deterministic responses. */
import assert from "node:assert/strict";
import { once } from "node:events";
import { createServer } from "node:http";
import { readFile, mkdir, mkdtemp, writeFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import puppeteer from "puppeteer-core";

const evidence = process.env.PI_TEST_ARTIFACTS;
const t = id => `[data-testid="${id}"]`;
const temp = await mkdtemp(path.join(tmpdir(), "brief-"));
const csv = path.join(temp, "список.csv");
await writeFile(csv, "Тема,Формат\nПрогулка,Видео");
const { relativePath } = JSON.parse(await readFile(".runtime/browser.json", "utf8"));
const catalog = { default: { model: "model-a", thinking: "high" },
  models: { "model-a": ["high", "medium"], "model-b": ["low", "off"] } };
const requests = [];
let loading = false;
let failCatalog = false;
const server = createServer(async (req, res) => {
  const json = (body, status = 200) => res.writeHead(status, { "Content-Type": "application/json" }).end(JSON.stringify(body));
  if (req.url === "/api/v1/codex-models") {
    if (failCatalog) return json({ detail: "SECRET: image_generate" }, 503);
    return json(catalog);
  }
  if (req.url === "/api/v1/runtime") return json({ pi: "unknown", codex: "unknown" });
  if (req.url === "/api/v1/generations" && req.method === "POST") {
    const chunks = [];
    for await (const chunk of req) chunks.push(chunk);
    const body = new Response(Buffer.concat(chunks), { headers: { "Content-Type": req.headers["content-type"] } });
    requests.push(await body.formData());
    while (loading) await new Promise(resolve => setTimeout(resolve, 10));
    return json({ detail: "Исправьте бриф" }, 422);
  }
  if (req.url === "/api/v1/generations") return json([]);
  const file = req.url.split("?")[0];
  if (file !== "/" && !/^\/assets\/[\w.-]+$/.test(file)) return res.writeHead(404).end();
  const mime = file.endsWith(".js") ? "application/javascript" : file.endsWith(".css") ? "text/css"
    : file.endsWith(".woff2") ? "font/woff2" : file.endsWith(".svg") ? "image/svg+xml" : "text/html";
  res.writeHead(200, { "Content-Type": mime }).end(await readFile(`frontend/dist${file === "/" ? "/index.html" : file}`));
});
const browser = await puppeteer.launch({ executablePath: path.resolve(relativePath), headless: true,
  args: ["--disable-dev-shm-usage", ...(process.getuid?.() === 0 || process.env.PI_TEST_NO_SANDBOX === "1" ? ["--no-sandbox"] : [])] });
try {
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const origin = `http://127.0.0.1:${server.address().port}/#/generations/new`;
  if (evidence) await mkdir(evidence, { recursive: true });
  const page = await browser.newPage();
  const client = await page.createCDPSession();
  page.setDefaultTimeout(7500);
  const errors = [];
  page.on("pageerror", e => { errors.push(String(e)); console.error(e); });
  async function shot(name) {
    await page.evaluate(() => document.fonts.ready);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    assert.equal(overflow, 0, name);
    if (evidence) await page.screenshot({path: path.join(evidence, `${name}.png`), fullPage: true});
  }
  const field = t("brief-input");
  const submit = t("submit-generation");
  const files = t("source-files");
  const input = s => page.$eval(s, el => el.value);
  const checked = s => page.$eval(s, el => el.checked);
  const active = s => page.evaluate(s => document.activeElement.matches(s), s);
  const names = () => page.$$eval(".wb-files bdi", nodes => nodes.map(n => n.textContent));
  const count = n => `input[data-count="${n}"]`;
  async function replaceBrief(text) {
    await page.waitForSelector(`${field}:enabled`);
    await page.focus(field);
    assert.ok(await active(field));
    await page.keyboard.down("Control");
    await page.keyboard.press("a");
    await page.keyboard.up("Control");
    if (text) await client.send("Input.insertText", { text });
    else await page.keyboard.press("Backspace");
    assert.equal(await input(field), text);
  }
  failCatalog = true;
  await page.goto(origin);
  await page.waitForSelector("form [role=alert] button");
  assert.doesNotMatch(await page.evaluate(() => document.body.innerText), /SECRET|image_generate/);
  await replaceBrief("Черновик");
  assert.ok(await page.$eval(submit, el => el.disabled));
  failCatalog = false;
  await page.click("form [role=alert] button");
  await page.waitForSelector(t("codex-model"));
  assert.equal(await input(field), "Черновик");
  await page.waitForSelector(`${submit}:enabled`);
  await replaceBrief("");
  assert.ok(await page.$eval(submit, el => el.disabled));
  await page.evaluate(() => document.activeElement.blur());
  assert.ok(await checked(count(10)));
  assert.ok(await checked(t("mode-carousel")));
  assert.equal(await page.$eval(t("model-settings"), el => el.open), false);
  for (const [width, height] of [[1280, 640], [1366, 680], [1440, 900], [390, 844], [320, 844]]) {
    await page.setViewport({ width, height });
    await page.evaluate(() => scrollTo(0, 0));
    await page.evaluate(() => document.fonts.ready);
    const positions = await page.evaluate(() => ["brief-input", "submit-generation"].map(id =>
      Math.round(document.querySelector(`[data-testid="${id}"]`).getBoundingClientRect().top + scrollY)));
    console.log("width, brief, submit", width, ...positions);
    const targets = await page.$$eval(".brief-count span", nodes => nodes.map(el => {
      const { width, height, top } = el.getBoundingClientRect();
      return { width, height, top };
    }));
    assert.ok(targets.every(el => el.width >= 44 && el.height >= 44));
    assert.equal(new Set(targets.map(el => el.top)).size, 2);
    const layout = await page.evaluate(() => {
      const field = document.querySelector("[data-testid=brief-input]");
      const submit = document.querySelector("[data-testid=submit-generation]");
      const box = field.getBoundingClientRect();
      const button = submit.getBoundingClientRect();
      return { font: parseFloat(getComputedStyle(field).fontSize), side: button.left > box.right,
        bottom: button.bottom, width: document.querySelector("form").clientWidth };
    });
    assert.equal(layout.side, width >= 960);
    if (width >= 960) {
      assert.ok(layout.width >= width * .92 && layout.font >= 32, JSON.stringify(layout));
      assert.ok(layout.bottom <= height, JSON.stringify(layout));
    }
    await shot(`brief-${width}`);
  }
  await page.focus(t("mode-carousel"));
  await page.keyboard.press("ArrowRight");
  assert.ok(await checked(t("mode-video")));
  await page.keyboard.press("Tab");
  assert.ok(await active(count(10)));
  await page.keyboard.press("ArrowLeft");
  assert.ok(await checked(count(9)));
  await page.click(`label:has(${count(2)}) span`);
  assert.ok(await checked(count(2)));
  await page.click(".brief-styles");
  await page.focus(`${t("model-settings")} summary`);
  await page.keyboard.press("Enter");
  await page.select(t("codex-model"), "model-b");
  assert.equal(await input(t("codex-thinking")), "low");
  await page.select(t("codex-thinking"), "off");
  const long = "🐾".repeat(32001);
  await replaceBrief(long);
  await page.waitForSelector("#brief-problem");
  assert.ok(await page.$eval(submit, el => el.disabled));
  const brief = "Прогулка с собакой\nВидео для владельцев";
  await replaceBrief(brief);
  await page.waitForSelector("#brief-problem", { hidden: true });
  console.log("OK: keyboard, count, model, long text");
  const fileInput = await page.$(files);
  assert.ok(await page.evaluate(() => {
    const dataTransfer = new DataTransfer();
    dataTransfer.items.add(new File(["x"], "missed.txt"));
    return !document.body.dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer }));
  }), "dropping outside the picker should not replace the page");
  assert.deepEqual(await names(), []);
  await fileInput.scrollIntoView();
  const rect = await fileInput.boundingBox();
  for (const type of ["dragEnter", "dragOver", "drop"]) {
    await client.send("Input.dispatchDragEvent", { type, x: rect.x + 5, y: rect.y + 5,
      data: { items: [], files: [csv], dragOperationsMask: 1 } });
  }
  await page.waitForSelector(".wb-files li");
  assert.deepEqual(await names(), ["список.csv"]);
  console.log("OK: single file drop");
  const duplicate = path.join(temp, "copy", "список.csv");
  await mkdir(path.dirname(duplicate));
  await writeFile(duplicate, "Удаляемая копия");
  await fileInput.uploadFile(duplicate);
  await page.waitForSelector(".wb-files li:nth-child(2)");
  assert.deepEqual(await names(), ["список.csv", "список.csv"]);
  await page.click("button[aria-label=\"Убрать список.csv, файл 2 из 2\"]");
  assert.ok(await active(".wb-files button"));
  const invalid = path.join(temp, ".hidden");
  await writeFile(invalid, "x");
  await fileInput.uploadFile(invalid);
  await page.waitForSelector(t("continue-without-files"));
  assert.ok(await page.$eval(submit, el => el.disabled));
  assert.deepEqual(await names(), ["список.csv"]);
  await page.click(t("continue-without-files"));
  assert.ok(await active(files));
  const filename = path.join(temp, `${"я".repeat(110)}.txt`);
  await writeFile(filename, "Длинное имя");
  await fileInput.uploadFile(filename);
  await page.waitForSelector(".wb-files li:nth-child(2)");
  await page.evaluate(() => { document.documentElement.dataset.uiSize = "larger"; });
  await shot("brief-expanded-320");
  await page.click(".wb-files li:last-child button");
  await page.evaluate(() => { document.documentElement.dataset.uiSize = "normal"; });
  await page.setViewport({ width: 390, height: 844 });
  await page.click(`${t("model-settings")} summary`);
  await shot("brief-ready-390");
  loading = true;
  await page.click(submit);
  await page.waitForFunction(() => document.body.innerText.includes("ждём подтверждения"));
  await page.$eval(submit, el => el.form.requestSubmit());
  assert.ok(await page.$eval(count(2), el => el.matches(":disabled")));
  assert.ok(await page.$eval(files, el => el.disabled));
  loading = false;
  await page.waitForFunction(() => document.body.innerText.includes("Исправьте бриф"));
  console.log("OK: rejected submission");
  assert.equal(requests.length, 1);
  const [form] = requests;
  assert.equal(form.get("text").replaceAll("\r\n", "\n"), brief);
  assert.deepEqual(["idea_count", "mode", "plan_styles", "model", "thinking"].map(k => form.get(k)),
    ["2", "video", "true", "model-b", "off"]);
  assert.equal(form.getAll("files").length, 1);
  assert.equal(await form.get("files").text(), await readFile(csv, "utf8"));
  assert.equal(await input(field), brief);
  assert.deepEqual(await names(), ["список.csv"]);
  assert.ok(await checked(count(2)));
  await page.waitForSelector("[role=alert]:focus");
  await shot("brief-rejected-390");
  await page.reload();
  await page.waitForSelector(t("codex-model"));
  assert.equal(await input(t("codex-thinking")), "off");
  assert.equal(await input(t("codex-model")), "model-b");
  assert.equal(requests.length, 1);
  await page.evaluateOnNewDocument(() => Object.defineProperty(navigator, "locks", { value: undefined }));
  await page.reload();
  await page.waitForFunction(() => document.body.innerText.includes("защищённому соединению"));
  await page.waitForSelector(t("codex-model"));
  assert.ok(await page.$eval(field, el => el.disabled));
  assert.ok(await page.$eval(submit, el => el.disabled));
  assert.doesNotMatch(await page.evaluate(() => document.body.innerText), /localhost|journal|SECRET/);
  assert.equal(requests.length, 1);
  assert.deepEqual(errors, []);
  console.log("OK: keyboard, count, model, long text, drop, duplicate names, CSV multipart, rejection, no double submit");
} catch (error) {
  if (evidence) {
    const pages = await browser.pages();
    await pages.at(-1)?.screenshot({ path: path.join(evidence, "brief-failure.png"), fullPage: true });
  }
  throw error;
} finally {
  loading = false;
  await browser.close();
  server.closeAllConnections();
  server.close();
  await rm(temp, { recursive: true, force: true });
}
