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
  await page.setViewport({ width, height: width === 1280 ? 640 : width === 1366 ? 650 : width === 1440 ? 900 : 844 });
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
    ideas: [idea, { ...idea, slot: 2, id: "two", title: "Куда пойдём?", steps: ["Другой кадр\nТекст: КУДА — пойдём!"] },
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
        choice: read(".idea-preview"), line: document.querySelector(".wb-description")?.clientWidth,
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
  const list = await shot("list");
  if (width >= 1280) assert.ok(list.choice >= 32 && list.row < 260);
  await clean();
  assert.equal(await page.$$eval("[data-testid=idea-row]", (rows) => rows.length), 3);
  assert.ok((await page.$eval(t("idea-row"), (el) => el.innerText)).includes("Встречаемся"));
  assert.equal(await page.$eval("[data-slot=\"2\"] .idea-preview", (el) => el.textContent), idea.description);
  await page.focus(t("idea-row"));
  await page.keyboard.press("Enter");
  await visible(".wb-steps");
  await clean();
  const first = await shot("script");
  const toggle = "h1 + button[aria-expanded]";
  assert.equal(await page.$(toggle), null);
  assert.ok(first.copy >= 24.75 && first.description >= 24.75);
  if (width >= 1280) {
    assert.ok(first.copy >= 47 && first.description >= 42 && first.line >= width * .6);
    assert.ok(first.copyY < 530);
  }
  assert.ok(await page.$eval(".wb-description", (el) =>
    el.getBoundingClientRect().top < document.querySelector(".idea-actions").getBoundingClientRect().top));
  assert.equal(await page.$eval(".idea-copy", (el) => el.innerText), caption);
  assert.deepEqual(await page.$$eval(".wb-reference a", (links) => links.map((a) => a.href)), [source.source, "https://example.org/2"]);
  await visible(`${t("edit-idea")}:enabled`);
  await page.focus(t("edit-idea"));
  await focusIs(t("edit-idea"));
  await page.keyboard.press("Enter");
  await focusIs(t("idea-title-input"));
  const editor = await shot("editor");
  assert.ok(editor.field >= 24.75);
  await clean();
  assert.equal(await page.$eval(t("idea-step-input"), (el) => el.value), caption);
  await page.locator(t("idea-step-input")).fill("В воскресенье\nв десять утра");
  await page.locator(".idea-editor .wb-secondary").click();
  await focusIs("[data-step=\"3\"]");
  assert.ok(await page.$(`${t("save-idea")}:disabled`));
  await page.locator("[aria-label=\"Что в кадре · Карточка 4\"]").fill("Тихий парк");
  assert.ok(await page.$(`${t("save-idea")}:enabled`));
  await page.locator("button[aria-label=\"Убрать карточку 4\"]").click();
  await focusIs("[data-step=\"2\"]");
  await page.locator(".idea-editor .wb-secondary").click();
  await page.locator("[aria-label=\"Что в кадре · Карточка 4\"]").fill("Тихий парк");
  await page.locator(".idea-editor .wb-secondary").click();
  await page.keyboard.type("Снова вместе!");
  await click("save-idea");
  await visible(".idea-editor .wb-link:disabled");
  assert.ok(await page.$(".idea-editor .wb-actions .wb-link:disabled"));
  saved.resolve();
  await visible(".idea-copy");
  await focusIs(t("edit-idea"));
  assert.deepEqual(writes[0].steps, [steps[0].replace(caption, "В воскресенье\nв десять утра"),
    ...steps.slice(1), "Тихий парк", "Снова вместе!"]);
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
  const note = t("batch-note");
  await page.locator(".idea-jump").click();
  await focusIs(".wb-order h2");
  await page.keyboard.press("Tab");
  await focusIs(note);
  if (width >= 1280) {
    assert.ok(await page.$eval(t("generate-batch"), (el) => el.getBoundingClientRect().bottom <= innerHeight));
  }
  const longNote = ["На первой карточке покажи озеро.",
    "Рядом с водой видна дорожка.",
    "В середине оставь место для текста.",
    "Сохрани порядок фотографий из сценария.",
    "В конце напомни про время встречи.",
    "Покажи вход в парк со стороны набережной."].join("\n");
  const fieldSize = () => page.$eval(note, (el) => {
    const style = getComputedStyle(el);
    const height = el.clientHeight - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom);
    return { lines: height / parseFloat(style.lineHeight), width: el.clientWidth, height, text: el.value };
  });
  const empty = await fieldSize();
  await page.keyboard.sendCharacter(longNote);
  await focusIs(note);
  await page.$eval(note, (el) => el.scrollIntoView({ block: "center" }));
  await shot("order");
  const filled = await fieldSize();
  console.log("order", width, empty.width, empty.lines, filled.width, filled.lines);
  assert.ok(empty.lines >= 4.9 && filled.lines >= 5.9);
  if (width >= 1280) assert.ok(filled.width >= width * .55);
  assert.equal(filled.text, longNote);
  await page.locator(".wb-order label:has(input[data-count=\"2\"]) span").click();
  assert.equal((await fieldSize()).text, longNote);
  await click("generate-batch");
  await focusIs("[data-testid=batch] h2");
  assert.equal(writes.length, 3);
  assert.equal(writes[2].creative_count, 2);
  assert.equal(writes[2].expected_revision, 2);
  assert.equal(writes[2].note, longNote);
  assert.equal(await page.$eval(".wb-order h2", (el) => el.innerText), "Новая серия");
  assert.equal((await fieldSize()).text, "");
  if (width === 1366) {
    await page.locator(".idea-jump").click();
    await page.focus(note);
    await page.keyboard.sendCharacter(longNote.repeat(5));
    const laptop = page.viewport();
    await page.setViewport({ width: 390, height: 844 });
    await focusIs(note);
    assert.equal((await fieldSize()).text, longNote.repeat(5));
    await page.setViewport(laptop);
    await page.keyboard.down("Control");
    await page.keyboard.press("a");
    await page.keyboard.up("Control");
    await page.keyboard.press("Backspace");
    assert.deepEqual(await fieldSize(), empty);
    await shot("new-series");
  }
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
  const heading = await page.$eval("h1", (el) => ({
    text: el.textContent, lines: el.clientHeight / parseFloat(getComputedStyle(el).lineHeight),
    height: el.scrollHeight, box: el.clientHeight,
  }));
  assert.equal(heading.text, idea.title);
  assert.ok(heading.lines < 3.1 && heading.height > heading.box);
  await page.focus(".wb-crumbs a[href=\"#/generations/g\"]");
  await page.keyboard.press("Tab");
  await focusIs("h1");
  await page.keyboard.press("End");
  await page.waitForFunction(() => document.querySelector("h1").scrollTop > 0);
  await page.keyboard.press("Tab");
  await focusIs(toggle);
  await page.keyboard.press("Enter");
  await visible(`${toggle}[aria-expanded="true"]`);
  assert.ok(await page.$eval("h1", (el, box) => el.clientHeight > box && getComputedStyle(el).maxHeight === "none" &&
    el.scrollTop === 0 && el.nextElementSibling.getAttribute("aria-controls") === el.id &&
    el.getBoundingClientRect().top < innerHeight, heading.box));
  if (await page.$("h1:focus")) await page.keyboard.press("Tab");
  await focusIs(toggle);
  await page.keyboard.press("Space");
  await visible(`${toggle}[aria-expanded="false"]`);
  const collapsed = await page.$eval("h1", (el) => ({
    clipped: el.clientHeight < el.scrollHeight, scroll: el.scrollTop,
    top: el.getBoundingClientRect().top, bottom: el.nextElementSibling.getBoundingClientRect().bottom,
  }));
  console.log("collapsed", width, collapsed);
  assert.ok(collapsed.clipped && collapsed.scroll === 0 && collapsed.top >= 0 && collapsed.bottom <= page.viewport().height);
  await focusIs(toggle);
  // A compositor update from End can arrive after the initial scroll reset.
  await page.$eval("h1", async (el) => {
    const start = performance.now();
    do {
      await new Promise(requestAnimationFrame);
      if (el.scrollTop !== 0 || el.firstElementChild.getBoundingClientRect().top < el.getBoundingClientRect().top) {
        throw new Error("The first line moved above the collapsed title");
      }
    } while (performance.now() - start < 250);
  });
  await click("retry-idea");
  await page.waitForNetworkIdle({ idleTime: 100 });
  assert.equal(writes.length, 4);
  await page.evaluate(() => localStorage.setItem("pi-studio.ui-size", "large"));
  await page.reload();
  await visible(".idea-copy");
  const restored = await shot("restored");
  assert.equal(restored.copy, first.copy);
  assert.equal(restored.description, first.description);
  if (width === 390) {
    await page.$eval("h1", (el) => { el.scrollTop = el.scrollHeight; });
    assert.ok(await page.$eval("h1", (el) => el.scrollTop > 0));
    idea = { ...idea, title: "Как собрать друзей на прогулку и договориться о встрече в парке в выходной день?" };
    // Let the background poll replace a scrolled title without remounting the page.
    await page.waitForFunction((title) => document.querySelector("h1").textContent === title, { timeout: 10000 }, idea.title);
    assert.equal(await page.$eval("h1", (el) => el.scrollTop), 0);
    await visible(toggle);
    await page.setViewport({ width: 1440, height: 940 });
    await page.waitForSelector(toggle, { hidden: true });
    await page.setViewport({ width, height: 844 });
    await visible(toggle);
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
  for (const width of [1366, 390, 1440, 320, 1280]) await exercise(browser, width);
  assert.deepEqual(errors, []);
} finally {
  await browser?.close();
  server.close();
}
