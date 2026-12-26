/** Exercise the built UI with synthetic idea responses and real browser storage. */
import assert from "node:assert/strict";
import { once } from "node:events";
import { mkdir, mkdtemp, readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import puppeteer from "puppeteer-core";

const evidence = process.env.PI_TEST_ARTIFACTS || await mkdtemp(join(tmpdir(), "ideas-"));
await mkdir(evidence, { recursive: true });
const t = (id) => `[data-testid="${id}"]`;
const { relativePath } = JSON.parse(await readFile(".runtime/browser.json", "utf8"));
const server = createServer(async (req, res) => {
  const name = req.url === "/" ? "index.html" : req.url.slice(1);
  if (!/^(?:index\.html|assets\/[\w.-]+)$/u.test(name)) return res.writeHead(404).end();
  const mime = { js: "text/javascript", css: "text/css", woff2: "font/woff2", svg: "image/svg+xml" };
  const bytes = await readFile(join("frontend/dist", name));
  res.writeHead(200, { "Content-Type": mime[name.split(".").pop()] || "text/html" }).end(bytes);
});
server.listen(0, "127.0.0.1");
await once(server, "listening");
const origin = `http://127.0.0.1:${server.address().port}`;
const errors = [];
const secret = "PRIVATE_FIXTURE";
const caption = "Встречаемся в субботу\nв десять утра";
const steps = [`Двое друзей у входа в парк.\nТекст: ${caption}`, "Скамейка у озера.\nТекст: Берём чай и плед", "До встречи!"];
const source = { source: "https://example.org/1", roles: ["story"], observation: secret, comments: 42, likes: 101 };

async function exercise(browser, width) {
  const page = await browser.newPage();
  page.on("pageerror", (e) => errors.push(e.message));
  page.setDefaultTimeout(7500);
  await page.setViewport({ width, height: width === 1440 ? 940 : 844 });
  let idea = {
    id: "one", slot: 1, generation_id: "g", revision: 1, status: "ready", title: "Утро в парке",
    description: "Друзья собираются на прогулку и выбирают место встречи.", steps, mode: "carousel",
    direction: `${secret} image_generate ${"внутренняя инструкция ".repeat(12)}`, batches: [],
    original_reference: { ...source, inspected: 6, adaptation: secret, comparison: secret,
      supporting: [{ ...source, source: "https://example.org/2", roles: ["language"] }] },
  };
  const generation = {
    id: "g", mode: idea.mode, text: "Пригласить друзей на прогулку.", status: "partial", created: 1,
    idea_count: 3, attachments: ["парк.jpg"], codex: { model: secret, thinking: secret },
    ideas: [idea, { ...idea, slot: 2, id: "two", title: "Маршрут вдоль озера", steps: ["Другой кадр\nТекст: Куда пойдём?"] },
      { ...idea, slot: 3, id: "three", title: secret, revision: 0, status: "running" }],
  };
  const writes = [];
  const load = Promise.withResolvers();
  const saved = Promise.withResolvers();
  let offline = false;
  await page.setRequestInterception(true);
  page.on("request", async (req) => {
    if (!req.url().startsWith(origin)) return req.abort();
    const url = new URL(req.url()).pathname;
    if (!url.startsWith("/api/v1/")) return req.continue();
    const json = (body, status = 200) => req.respond({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (url.endsWith("/generations/g")) {
      await load.promise;
      return json(generation);
    }
    if (url.endsWith("/ideas/one") && req.method() === "GET") return offline ? json({}, 503) : json(idea);
    if (req.method() === "GET") return json(null);
    const data = JSON.parse(req.postData());
    writes.push(data);
    if (req.method() === "PATCH") {
      await saved.promise;
      idea = { ...idea, title: data.title, description: data.description, steps: data.steps, revision: idea.revision + 1 };
      return json({});
    }
    if (url.endsWith("/batches")) {
      idea = { ...idea, batches: [{ id: data.id, revision: idea.revision, note: data.note, creatives: [] }] };
    }
    return json({ id: data.id }, 202);
  });
  const visible = (s) => page.waitForSelector(s, { visible: true });
  const click = (id) => page.locator(t(id)).click();
  const focusIs = (selector) => page.waitForFunction((s) => document.activeElement.matches(s), {}, selector);
  const shot = async (label) => {
    const sizes = await page.evaluate(async () => {
      await document.fonts.ready;
      const read = (s) => document.querySelector(s) && parseFloat(getComputedStyle(document.querySelector(s)).fontSize);
      const top = (s) => Math.round(document.querySelector(s)?.getBoundingClientRect().top + scrollY);
      return { overflow: document.documentElement.scrollWidth - innerWidth, title: read("h1"), row: top(".wb-row"),
        copyY: top(".wb-steps p"), editY: top("[data-testid=edit-idea]"),
        description: read(".wb-description"), copy: read(".wb-steps p"), field: read("[data-testid=idea-step-input]") };
    });
    console.log(label, width, JSON.stringify(sizes));
    assert.ok(sizes.overflow <= 1);
    await page.screenshot({ path: join(evidence, `${label}-${width}.png`) });
    return sizes;
  };
  const clean = async () => assert.equal(await page.evaluate((s) => document.body.textContent.includes(s), secret), false);
  await page.goto(`${origin}/#/generations/g`, { waitUntil: "domcontentloaded" });
  await visible("[role=status]");
  load.resolve();
  await visible(t("idea-row"));
  await shot("list");
  await clean();
  assert.equal(await page.$$eval("[data-testid=idea-row]", (rows) => rows.length), 3);
  assert.ok((await page.$eval(t("idea-row"), (el) => el.innerText)).includes("Встречаемся"));
  await page.focus(t("idea-row"));
  await page.keyboard.press("Enter");
  await visible(".wb-steps");
  await clean();
  const first = await shot("script");
  assert.ok(first.copy >= 24.75 && first.description >= 24.75);
  assert.equal(await page.$eval(".idea-copy", (el) => el.innerText), caption);
  assert.deepEqual(await page.$$eval(".wb-reference a", (links) => links.map((a) => a.href)), [source.source, "https://example.org/2"]);
  await page.focus(t("edit-idea"));
  await page.keyboard.press("Enter");
  await focusIs(t("idea-title-input"));
  const editor = await shot("editor");
  assert.ok(editor.field >= 24.75);
  await clean();
  assert.equal(await page.$eval(t("idea-step-input"), (el) => el.value), caption);
  await page.locator(t("idea-step-input")).fill("В воскресенье\nв десять утра");
  await page.locator(".idea-editor .wb-secondary").click();
  await focusIs("[data-step=\"3\"]");
  await page.locator("button[aria-label=\"Убрать карточку 4\"]").click();
  await focusIs("[data-step=\"2\"]");
  await click("save-idea");
  await visible(".idea-editor .wb-link:disabled");
  assert.ok(await page.$(".idea-editor .wb-actions .wb-link:disabled"));
  saved.resolve();
  await visible(".idea-copy");
  await focusIs(t("edit-idea"));
  assert.deepEqual(writes[0].steps, [steps[0].replace(caption, "В воскресенье\nв десять утра"), ...steps.slice(1)]);
  assert.equal(writes[0].expected_revision, 1);
  await click("revise-idea");
  await focusIs(t("revision-note"));
  await page.keyboard.type("Сохранить");
  await click("revise-idea");
  await click("revise-idea");
  assert.equal(await page.$eval(t("revision-note"), (el) => el.value), "Сохранить");
  assert.ok(await page.$(`${t("generate-batch")}:disabled`));
  await click("submit-revision");
  await focusIs(".idea-script h2");
  assert.equal(writes[1].note, "Сохранить");
  assert.equal(writes[1].expected_revision, 2);
  if (await page.$(".wb-order select")) await page.select(".wb-order select", "2");
  else await page.locator(".wb-order label:has(input[data-count=\"2\"]) span").click();
  await page.locator(t("batch-note")).fill("Показать озеро");
  await click("generate-batch");
  await focusIs("[data-testid=batch] h2");
  assert.equal(writes.length, 3);
  assert.equal(writes[2].creative_count, 2);
  assert.equal(writes[2].expected_revision, 2);
  assert.equal(writes[2].note, "Показать озеро");
  await click("delete-idea");
  await focusIs(".wb-tail .wb-secondary");
  await page.keyboard.press("Enter");
  await focusIs(t("delete-idea"));
  assert.equal(writes.length, 3);
  offline = true;
  await page.reload();
  await visible("[role=alert]");
  offline = false;
  idea = { ...idea, title: "Оченьдлинноеназвание".repeat(12), steps: ["Сцена\nТекст: " + "А".repeat(400)],
    status: "failed", error: "Не удалось связаться со студией." };
  await page.locator("[role=alert] button").click();
  await visible(t("retry-idea"));
  await shot("failure");
  await click("retry-idea");
  await page.waitForNetworkIdle({ idleTime: 100 });
  assert.equal(writes.length, 4);
  if (await page.$(".ui-size select")) {
    const previous = await page.$eval(".ui-size select", (el) => el.value);
    await page.select(".ui-size select", "larger");
    await page.reload();
    await visible(".idea-copy");
    assert.equal(await page.$eval(".ui-size select", (el) => el.value), "larger");
    const zoom = await shot("larger");
    assert.ok(zoom.copy > first.copy && zoom.description > first.description);
    await page.select(".ui-size select", previous);
  }
  generation.ideas = [];
  await page.goto(`${origin}/#/generations/g`);
  await visible(".idea-list .wb-panel .wb-link");
  assert.equal(await page.$(t("ideas-progress")), null);
  await page.close();
}

let browser;
try {
  browser = await puppeteer.launch({ executablePath: resolve(relativePath), headless: true,
    args: ["--disable-dev-shm-usage", ...(process.getuid?.() === 0 || process.env.PI_TEST_NO_SANDBOX === "1" ? ["--no-sandbox"] : [])] });
  for (const width of [390, 1440, 320]) await exercise(browser, width);
  assert.deepEqual(errors, []);
} finally {
  await browser?.close();
  server.close();
}
