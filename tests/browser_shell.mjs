/** Run with Node after building frontend/. Only neutral local fixtures are served. */
import assert from "node:assert/strict";
import { mkdir, mkdtemp, readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { EventEmitter, once } from "node:events";
import puppeteer from "puppeteer-core";

const root = fileURLToPath(new URL("../", import.meta.url));
const out = process.argv[2] || process.env.PI_TEST_ARTIFACTS || await mkdtemp("/tmp/pi-shell-");
const before = process.argv.includes("--before");
await mkdir(out, { recursive: true });
const rows = [
  "Выбрать занятие для щенка",
  "Подготовить карусель о поиске зоотакси до вокзала",
  "Показать, как найти мастера по стрижке когтей",
  "Подобрать занятия для двух собак",
  "Рассказать о поездке с питомцем",
  `${"Пример длинного запроса ".repeat(70)}Жёлтый фон`,
  "А".repeat(2000),
].map((text, i) => ({
  text, id: crypto.randomUUID(), mode: i % 2 ? "carousel" : "video", created: 1798250000 - i * 3600,
  status: ["ready", "running", "queued", "partial", "failed"][i % 5],
}));
const caption = "Подпись с переносом\nВторая строка";
const archive = rows.map((row, i) => ({
  ...row, started: row.created, status: i === 3 ? "failed" : "done", mode: "carousel",
  text: i === 0 ? `${row.text}\n${"Сохранить порядок и переносы строк. ".repeat(15)}` : row.text,
  caption: i === 3 ? null : i === 1 ? `Другая подпись ${"я".repeat(250)}` : caption,
  files: i === 3 ? [] : ["01.png", "02.png", "Подпись.txt", "Материалы.zip"],
  answer: `RAW_PRIVATE direction · image_generate\n${"Служебное объяснение. ".repeat(26)}`,
}));
const mime = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".woff2": "font/woff2", ".svg": "image/svg+xml" };
const { relativePath } = JSON.parse(await readFile(path.join(root, ".runtime/browser.json"), "utf8"));
const browser = await puppeteer.launch({ executablePath: path.join(root, relativePath),
  args: ["--disable-dev-shm-usage", ...(process.getuid?.() === 0 || process.env.PI_TEST_NO_SANDBOX === "1" ? ["--no-sandbox"] : [])] });

async function run(width) {
  const context = await browser.createBrowserContext();
  const page = await context.newPage();
  page.setDefaultTimeout(5000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.setViewport({ width, height: width > 600 ? 940 : 844 });
  let listFailure = false;
  let archiveFailure = false;
  let releaseList;
  let releaseDetail;
  let releaseFifth;
  const delayed = new EventEmitter();
  const pendingList = new Promise((resolve) => { releaseList = resolve; });
  const pendingDetail = new Promise((resolve) => { releaseDetail = resolve; });
  const pendingFifth = new Promise((resolve) => { releaseFifth = resolve; });
  let first = true;
  let data = rows;
  await page.setRequestInterception(true);
  page.on("request", async (req) => {
    const url = new URL(req.url());
    const route = url.pathname;
    const json = (body, status = 200) => req.respond({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (url.protocol === "data:") return req.continue();
    if (url.origin !== "http://127.0.0.1" || req.method() !== "GET") {
      errors.push(req.url());
      return req.abort();
    }
    if (route === "/api/v1/runtime") return json({});
    if (route === "/api/v1/codex-models") return json({ default: { model: "test", thinking: "high" }, models: { test: ["high"] } });
    if (route === "/api/v1/generations") {
      if (first) {
        first = false;
        if (!before) await pendingList;
      }
      return listFailure ? json({ detail: "RAW_PRIVATE" }, 503) : json(data);
    }
    if (route.startsWith("/api/v1/generations/")) return json({ ...rows[5], attachments: [], idea_count: 1, ideas: [] });
    if (route === "/api/v1/requests") return json(archive);
    if (route.endsWith(".png")) {
      const n = route.endsWith("01.png") ? 1 : 2;
      return req.respond({ contentType: "image/svg+xml", body:
        `<svg xmlns="http://www.w3.org/2000/svg" width="420" height="270"><rect width="100%" height="100%" fill="${n === 1 ? "#e5f7df" : "#f4f2ee"}"/><text x="50%" y="55%" font-size="38" text-anchor="middle">Карточка ${n}</text></svg>` });
    }
    if (route.startsWith("/api/v1/requests/")) {
      const item = archive.find((entry) => route.endsWith(entry.id));
      if (item === archive[2]) {
        delayed.emit("start");
        await pendingDetail;
      }
      if (item === archive[4]) await pendingFifth;
      return archiveFailure ? json({ detail: "RAW_PRIVATE" }, 500) : json(item);
    }
    if (route === "/favicon.ico") return req.respond({ status: 204 });
    const asset = route === "/" ? "index.html" : path.basename(route);
    const body = await readFile(path.join(root, "frontend/dist", route.startsWith("/assets/") ? "assets" : "", asset));
    return req.respond({ contentType: mime[path.extname(asset)], body });
  });
  const snap = async (name) => {
    await page.evaluate(() => document.fonts.ready);
    const metrics = await page.evaluate(() => ({
      width: document.documentElement.scrollWidth,
      sizes: Object.fromEntries(["body", "h1", "#caption", ".wb-row-body strong", ".wb-field textarea"].map((selector) => {
        const el = document.querySelector(selector);
        return [selector, el && getComputedStyle(el).fontSize];
      })),
      visible: [...document.querySelectorAll(".wb-row")].filter((el) => el.getBoundingClientRect().bottom <= innerHeight).length,
      cover: document.querySelector("#images img")?.getBoundingClientRect().top,
      scrollY: window.scrollY,
    }));
    console.log(name, width, JSON.stringify(metrics));
    await page.screenshot({ path: `${out}/${name}-${width}.png` });
    if (!before) assert.ok(metrics.width <= width);
    if (!before && name === "archive") {
      assert.equal(metrics.scrollY, 0);
      assert.ok(metrics.cover > 0 && metrics.cover < (width > 600 ? 940 : 844));
    }
  };
  const row = "[data-testid=generation-row]";
  const openArchive = "[data-testid=legacy-requests]";
  const search = ".brief-search input";
  const noLeaks = async () => assert.doesNotMatch(await page.$eval("body", (e) => e.textContent), /RAW_PRIVATE|image_generate/);
  const keyboardRing = async () => assert.ok(await page.evaluate(() => {
    const style = getComputedStyle(document.activeElement);
    return style.outlineStyle !== "none" && parseFloat(style.outlineWidth) >= 2;
  }), "Keyboard focus must remain visible on links and buttons");
  const regionMarker = async (selector) => assert.ok(await page.$eval(selector, (region) => {
    const marker = getComputedStyle(region, "::before");
    return getComputedStyle(region).outlineStyle === "none" && parseFloat(marker.width) <= 64
      && parseFloat(marker.borderTopWidth) >= 2;
  }), "Region focus should have a short marker instead of a full outline");
  const sizeLabel = async () => {
    const result = await page.$eval(".ui-size", (label) => {
      const box = (el) => el.getBoundingClientRect();
      const text = box(label.querySelector("span"));
      const select = box(label.querySelector("select"));
      return {
        secondRow: select.top >= box(document.querySelector(".brand-link")).bottom,
        inlineLabel: text.width > 40 && text.right < select.left && text.top >= select.top && text.bottom <= select.bottom,
      };
    });
    console.log("size control", page.viewport().width, result);
    if (width === 320) assert.ok(result.secondRow);
    if (result.secondRow) assert.ok(result.inlineLabel, `Missing size label at ${width}`);
  };
  try {
    await page.goto("http://127.0.0.1/", { waitUntil: "domcontentloaded" });
    if (!before) {
      await page.waitForSelector(".wb-loading");
      await page.keyboard.press("Tab");
      assert.equal(await page.evaluate(() => document.activeElement.className), "skip-link");
      await keyboardRing();
      await page.keyboard.press("Enter");
      assert.equal(await page.evaluate(() => document.activeElement.id), "workspace");
      await regionMarker("#workspace");
      releaseList();
    }
    await page.waitForSelector(row);
    await snap("list");
    if (!before) {
      await sizeLabel();
      assert.equal(await page.evaluate(() => document.fonts.check("700 20px \"Nunito Sans\"", "Проверка")), true);
      assert.ok(await page.$eval(".brand-link img", (e) => e.naturalWidth > 0));
      await page.focus(search);
      await page.keyboard.type("желтый");
      await page.waitForFunction((s) => document.querySelectorAll(s).length === 1, {}, row);
      assert.match(await page.$eval(row, (e) => e.innerText), /Жёлтый/);
      await page.keyboard.press("Tab");
      await keyboardRing();
      if (width === 390) await snap("clear-focus");
      await page.keyboard.press("Tab");
      await keyboardRing();
      if (width === 390) await snap("row-focus");
      await page.keyboard.press("Enter");
      await page.waitForSelector("[data-testid=generation-page]");
      assert.equal(await page.evaluate(() => document.activeElement.id), "workspace");
      await page.goBack();
      await page.waitForSelector(`${row}:focus`);
      assert.equal(await page.$eval(search, (input) => input.value), "желтый");
      await page.click(".brief-search button");
      await page.keyboard.type("нетсовпадений");
      await page.waitForSelector(".wb-empty");
      await page.click(".brief-search button");
      await page.select(".ui-size select", "larger");
      listFailure = true;
      await page.reload({ waitUntil: "domcontentloaded" });
      await page.waitForSelector(".wb-alert");
      await noLeaks();
      listFailure = false;
      await page.click(".wb-alert button");
      await page.waitForSelector(row);
      assert.equal(await page.$eval(".ui-size select", (input) => input.value), "larger");
      await snap("larger");
      await sizeLabel();
      if (width === 390) {
        await page.setViewport({ width: 601, height: 844 });
        await sizeLabel();
        await page.screenshot({ path: `${out}/larger-601.png` });
        await page.setViewport({ width, height: 844 });
      }
      await page.select(".ui-size select", "normal");
    }
    if (before) await page.click(openArchive);
    else {
      assert.equal(await page.$("header a[href=\"#/requests\"]"), null);
      await page.goto("http://127.0.0.1/#/requests");
    }
    await page.waitForSelector("#caption");
    await page.evaluate(() => Promise.all(Array.from(document.images, (img) => {
      img.loading = "eager";
      return img.decode();
    })));
    await snap("archive");
    if (before) return;
    await noLeaks();
    assert.equal(await page.$eval("#caption", (e) => e.innerText), caption);
    assert.equal(await page.$$eval("#links a", (links) => links.map((a) => a.download).join("|")), "Материалы.zip|01.png|02.png|Подпись.txt");
    for (const [size, scale] of [["normal", 1], ["large", 1.125], ["larger", 1.25]]) {
      await page.select(".ui-size select", size);
      await sizeLabel();
      const px = await page.$eval("#caption", (e) => parseFloat(getComputedStyle(e).fontSize));
      console.log("caption", width, size, px);
      assert.ok(px >= (width > 600 ? 24.75 : 21.375) * scale, `caption ${size}: ${px}`);
    }
    const pick = async (n) => {
      const selector = `#history li:nth-child(${n}) button`;
      await page.$eval(selector, async (el) => {
        el.scrollIntoView({ block: "center" });
        await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      });
      await page.click(selector);
      await page.waitForSelector(`${selector}[aria-current]`);
    };
    const started = once(delayed, "start", { signal: AbortSignal.timeout(5000) });
    await pick(3);
    await started;
    await page.waitForSelector(".archive-detail [role=status]");
    await page.waitForSelector("#history li:nth-child(3) button:focus");
    await pick(2);
    await page.waitForFunction(() => document.querySelector("#caption")?.textContent.startsWith("Другая"));
    await page.waitForSelector(".archive-detail:focus");
    const late = page.waitForResponse((response) => response.url().endsWith(archive[2].id));
    releaseDetail();
    assert.equal((await (await late).json()).id, archive[2].id);
    await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    await snap("long");
    assert.ok(await page.$eval("#images img", (el) => el.getBoundingClientRect().top < innerHeight / 2));
    assert.match(await page.$eval("#caption", (e) => e.innerText), /Другая/);
    await page.reload({ waitUntil: "domcontentloaded" });
    await page.waitForFunction(() => document.querySelector("#caption")?.textContent.startsWith("Другая"));
    archiveFailure = true;
    await pick(4);
    await page.waitForSelector(".error-message");
    await page.waitForSelector(".archive-detail:focus");
    assert.equal(await page.$("#caption"), null);
    await noLeaks();
    archiveFailure = false;
    await page.click(".button-quiet");
    await page.waitForSelector(".status-badge--failed");
    await noLeaks();
    await pick(5);
    await page.waitForSelector(".archive-detail [role=status]");
    await page.focus(search);
    await page.keyboard.type("щенка");
    await page.waitForFunction(() => document.querySelectorAll("#history button").length === 1);
    releaseFifth();
    await page.waitForSelector("#caption");
    assert.ok(await page.$(`${search}:focus`));
    await page.keyboard.press("Tab");
    await page.keyboard.press("Tab");
    await page.keyboard.press("Enter");
    await page.waitForSelector(".archive-detail:focus #caption");
    await regionMarker(".archive-detail");
    if (width === 320) await snap("chosen-focus");
    assert.equal(await page.$eval("#caption", (e) => e.innerText), caption);
    await page.click("summary");
    assert.equal(await page.$eval("#brief", (e) => e.textContent), archive[0].text);
    await noLeaks();
    data = [];
    await page.click(".brand-link");
    await page.waitForSelector(".wb-empty h3");
    await snap("empty");
    await page.click("[data-testid=new-generation]");
    await page.waitForSelector("[data-testid=brief-input]");
    await snap("form");
    assert.deepEqual(errors, []);
  } catch (error) {
    await page.screenshot({ path: `${out}/failure-${width}.png` });
    throw error;
  } finally { await context.close(); }
}
try {
  for (const width of [390, 1440, 320]) await run(width);
  console.log("PASS", out);
} finally { await browser.close(); }
