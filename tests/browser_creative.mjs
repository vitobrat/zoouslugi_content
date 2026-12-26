/** Verify the production bundle against synthetic version and chat races in Chrome. */
import assert from "node:assert/strict";
import { mkdir, mkdtemp, readFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import puppeteer from "puppeteer-core";

const root = fileURLToPath(new URL("../", import.meta.url));
const out = process.env.PI_TEST_ARTIFACTS || await mkdtemp(path.join(tmpdir(), "creative-"));
await mkdir(out, { recursive: true });
const { relativePath } = JSON.parse(await readFile(path.join(root, ".runtime/browser.json"), "utf8"));
const browser = await puppeteer.launch({ executablePath: path.join(root, relativePath), headless: true,
  args: ["--disable-dev-shm-usage", ...(process.getuid?.() === 0 || process.env.PI_TEST_NO_SANDBOX === "1" ? ["--no-sandbox"] : [])] });
const t = (id) => `[data-testid="${id}"]`;
const version = (number) => ({
  id: `v${number}`, parent_id: number === 1 ? null : "v1", number,
  description: `Прогулка у реки · ${number}\n\nТихая набережная, большой мост и маленький пёс.\n${"З".repeat(90)}`,
  files: [...Array.from({ length: 10 }, (_, i) => `${i + 1}.png`), "Скачать.zip"],
});
const draft = "Замени последнюю строку\nСохрани остальной текст";
const question = "А что на последней карточке?";
const error = "Текущая версия изменилась. Сверьте результат и отправьте сообщение ещё раз.";
const api = "/api/v1/creatives/sample";
const origin = "http://127.0.0.1:31001";
const graphic = `<svg xmlns="http://www.w3.org/2000/svg" width="360" height="450">
  <rect width="360" height="450" fill="#e1f3eb"/><path d="M0 300 Q160 135 360 300V450H0" fill="#84c9cb"/>
  <circle cx="200" cy="134" r="52" fill="#efb761"/><text x="24" y="400" font-size="29">Прогулка у реки</text></svg>`;

async function check(width) {
  const page = await browser.newPage();
  page.setDefaultTimeout(7500);
  const errors = [];
  const sends = [];
  const item = { id: "sample", idea_id: "idea", title: "Прогулка у реки", status: "ready", slot: 1,
    current_id: "v2", original_id: "v1", mode: "carousel", versions: [version(1), version(2)],
    direction: "image_generate " + "машинная инструкция ".repeat(54),
    messages: [
      { id: "1", status: "ready", role: "user", text: question },
      { id: "2", status: "ready", role: "assistant", text: "На ней мост." },
      { id: "3", status: "ready", role: "assistant", text: "План генерации: image_generate" },
      { id: "4", status: "ready", role: "tool", text: "Технический отчёт" },
    ] };
  await page.setViewport({ width, height: width === 1366 ? 650 : width === 1440 ? 900 : 844 });
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.setRequestInterception(true);
  let release;
  const loading = new Promise((resolve) => { release = resolve; });
  const conflict = Promise.withResolvers();
  let unavailable = width === 320;
  // Hold the real journal's open notification until the result is interactive.
  const gate = width === 390 && await page.evaluateOnNewDocument(() => {
    const open = indexedDB.open.bind(indexedDB);
    indexedDB.open = (...args) => {
      const request = open(...args);
      if (args[0] === "pi-workbench-commands") request.addEventListener("success", (event) => {
        event.stopImmediatePropagation();
        window.resumeJournal = () => request.dispatchEvent(new Event("success"));
      }, { once: true });
      return request;
    };
  });
  page.on("request", async (req) => {
    const url = new URL(req.url());
    if (url.origin !== origin) return req.abort();
    const file = url.pathname;
    const json = (body, status = 200) => req.respond({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (file === api) {
      await loading;
      return json(item);
    }
    if (file === "/api/v1/generations") return json([]);
    if (file === "/api/v1/runtime") return json(null);
    if (file === `${api}/messages`) {
      const body = JSON.parse(req.postData());
      sends.push(body);
      if (width === 1440 && sends.length === 1) return req.abort();
      if (body.expected_version_id === "v2") {
        item.current_id = "v1";
        await conflict.promise;
        return json({ detail: error }, 409);
      }
      item.messages.push({ ...body, role: "user", status: "queued" });
      return json({ id: body.id }, 202);
    }
    if (file.startsWith("/api/v1/versions/")) {
      if (unavailable && file.endsWith("/v1/files/1.png")) return req.respond({ status: 503 });
      return req.respond({ contentType: "image/svg+xml", body: graphic });
    }
    if (file === "/" || /^\/assets\/[\w.-]+$/u.test(file)) {
      const contentType = file === "/" ? "text/html" : file.endsWith(".js") ? "application/javascript"
        : file.endsWith(".woff2") ? "font/woff2" : file.endsWith(".svg") ? "image/svg+xml" : "text/css";
      return req.respond({ contentType, body: await readFile(path.join(root, "frontend/dist", file === "/" ? "index.html" : file)) });
    }
    return json({}, 404);
  });
  const snap = (name) => page.screenshot({ path: path.join(out, `${name}-${width}.png`) });
  const titleToggle = ".wb-head h1 + button[aria-controls]";
  const sameRow = () => page.evaluate(() => {
    const title = document.querySelector(".wb-gallery h2").getBoundingClientRect();
    const link = document.querySelector(".wb-gallery a[download]").getBoundingClientRect();
    return title.top < link.bottom && title.bottom > link.top;
  });
  try {
    await page.goto(`${origin}/#/creatives/sample`, { waitUntil: "domcontentloaded" });
    await page.waitForSelector(t("creative-page"));
    assert.equal(await page.$(t("result-gallery")), null);
    release();
    await page.waitForSelector(t("slide-image"));
    await page.evaluate(async () => { await document.fonts.ready; });
    const metrics = await page.evaluate(() => ({
      width: document.documentElement.scrollWidth,
      visualTop: Math.round(document.querySelector(".wb-stage").getBoundingClientRect().top),
      caption: getComputedStyle(document.querySelector(".wb-caption p")).fontSize,
      chat: getComputedStyle(document.querySelector(".wb-thread p")).fontSize,
      editor: getComputedStyle(document.querySelector(".wb-chat textarea")).fontSize,
    }));
    console.log(width, metrics);
    await snap("publication");
    assert.equal(await page.$(titleToggle), null);
    assert.ok(metrics.width <= width + 1);
    assert.ok(metrics.visualTop < 620, "Preview pushed below the fold");
    if (width >= 1280) {
      assert.ok(metrics.visualTop <= 220, JSON.stringify(metrics));
      assert.ok(parseFloat(metrics.caption) >= 32 && parseFloat(metrics.editor) >= 32);
    }
    assert.ok(await sameRow(), "The download and version should share one row");
    for (const prop of ["caption", "chat", "editor"]) assert.ok(parseFloat(metrics[prop]) >= 24.75);
    assert.doesNotMatch(await page.content(), /image_generate|Технический отчёт/u);
    assert.deepEqual(await page.$$eval(`${t("chat-message")} p`, (rows) => rows.map((r) => r.textContent)), [question, "На ней мост."]);
    await page.focus(t("slide-thumb"));
    await page.keyboard.press("End");
    assert.equal(await page.$eval(t("slide-position"), (el) => el.innerText), "Карточка 10 из 10");
    assert.equal(await page.evaluate(() => document.activeElement.getAttribute("aria-pressed")), "true");
    await page.keyboard.press("ArrowLeft");
    assert.match(await page.$eval(t("slide-image"), (el) => el.src), /v2\/files\/9.png$/u);
    await page.click(`${t("version-tab")}[data-number="1"]`);
    if (unavailable) {
      const selected = `${t("slide-thumb")}[aria-pressed="true"]`;
      await page.waitForSelector(".wb-stage [role=alert]");
      await page.waitForSelector(`${selected} span:only-child`, { visible: true });
      assert.equal(await page.$eval(selected, (button) => button.innerText), "01");
      assert.equal(await page.$(`${selected} img`), null);
      await snap("image-error");
      unavailable = false;
      await page.locator(".wb-stage button").click();
      await page.waitForFunction((main, thumb) => {
        const image = document.querySelector(main);
        const preview = document.querySelector(thumb);
        return image?.naturalWidth > 0 && preview?.naturalWidth > 0 && preview.currentSrc === image.currentSrc;
      }, {}, t("slide-image"), `${selected} img`);
      await page.$eval(selected, (button) => button.scrollIntoView({ block: "center" }));
      await snap("image-restored");
    }
    assert.match(await page.$eval(t("slide-image"), (el) => el.src), /v1\/files\/1.png$/u);
    assert.match(await page.$eval(t("download"), (el) => el.href), /v1\/files/u);
    await page.evaluate(() => Object.defineProperty(navigator, "clipboard", { configurable: true,
      value: { writeText: async (value) => { window.copied = value; } } }));
    await page.click(t("copy-caption"));
    assert.equal(await page.evaluate(() => window.copied), item.versions[0].description);
    await page.evaluate(() => { navigator.clipboard.writeText = async () => { throw new Error("Denied"); }; });
    await page.click(t("copy-caption"));
    assert.equal(await page.evaluate(() => getSelection().toString()), item.versions[0].description);
    if (gate) {
      await page.removeScriptToEvaluateOnNewDocument(gate.identifier);
      await page.waitForFunction(() => typeof window.resumeJournal === "function");
      assert.ok(await page.$(`${t("rename-creative")}:disabled`));
      await page.click(t("rename-creative"));
      assert.equal(await page.$(t("creative-title-input")), null);
      await page.evaluate(() => window.resumeJournal());
    }
    await page.waitForSelector(`${t("rename-creative")}:enabled`);
    await page.click(t("rename-creative"));
    await page.waitForSelector(`${t("creative-title-input")}:enabled:focus`);
    if (gate) await snap("rename-ready");
    await page.keyboard.press("Escape");
    await page.waitForSelector(`${t("rename-creative")}:focus`);
    await page.click(t("jump-chat"));
    await page.waitForSelector(`${t("chat-input")}:focus`);
    if (width >= 1280) {
      assert.ok(await page.evaluate(() => {
        const preview = document.querySelector(".wb-stage").getBoundingClientRect();
        const form = document.activeElement.form.getBoundingClientRect();
        return preview.top >= 0 && preview.bottom <= innerHeight && form.left > preview.right &&
          form.top >= 0 && form.bottom <= innerHeight;
      }), "Chat and the current preview must fit together");
    }
    await page.keyboard.sendCharacter(draft);
    await snap("draft");
    await page.keyboard.down("Control");
    await page.keyboard.press("Enter");
    await page.keyboard.up("Control");
    // Let a real background poll replace the branch while the write is still in flight.
    if (width === 390) {
      await page.waitForSelector(`${t("version-tab")}[data-current="true"][data-number="1"]`, { timeout: 12000 });
      await page.waitForSelector(`${t("rebase-draft")}:disabled`);
    }
    if (width === 1440) {
      // Reopen an unconfirmed journal entry after a different tab changed the branch.
      await page.waitForSelector(t("pending-command"));
      item.current_id = "v1";
      await page.reload();
      await page.waitForSelector(`${t("version-tab")}[data-current="true"][data-number="1"]`);
      await page.locator(`${t("pending-command")} button`).click();
    }
    conflict.resolve();
    await page.waitForSelector(`${t("rebase-draft")}:enabled`);
    await page.evaluate(() => { location.hash = "/"; });
    await page.waitForSelector(t("generation-library"));
    await page.goBack();
    await page.waitForSelector(`${t("rebase-draft")}:enabled`);
    assert.equal(await page.$eval(t("chat-input"), (el) => el.value), draft);
    assert.match(await page.$eval(t("chat-input"), (el) => el.labels[0].innerText), /Черновик к версии 2/u);
    await page.$eval(t("rebase-draft"), (el) => el.scrollIntoView({ block: "center" }));
    await snap("conflict");
    await page.$eval(t("chat-input"), (el) => el.form.requestSubmit());
    if (width === 1440) assert.deepEqual(sends[0], sends[1]);
    assert.equal(sends.length, width === 1440 ? 2 : 1);
    assert.equal(await page.$eval(t("send-message"), (el) => el.disabled), true);
    await page.click(t("rebase-draft"));
    await page.waitForSelector(`${t("send-message")}:enabled`);
    assert.equal(await page.$eval(t("chat-input"), (el) => el.value), draft);
    await page.click(t("send-message"));
    await page.waitForSelector(`${t("chat-message")}[data-status="queued"]`);
    assert.deepEqual(sends.slice(-2).map((s) => [s.expected_version_id, s.text]), [["v2", draft], ["v1", draft]]);
    assert.notEqual(sends[0].id, sends.at(-1).id);
    console.log("Rejected draft", width, sends.map((s) => s.expected_version_id), "distinct ids", new Set(sends.map((s) => s.id)).size);
    item.error = "Stack trace /tmp/private/session_id";
    item.status = "failed";
    item.title = "Прогулка".repeat(60);
    item.versions = Array.from({ length: 24 }, (_, i) => version(i + 1));
    await page.reload();
    await page.waitForSelector(t("retry-creative"));
    await page.waitForSelector(t("slide-image"));
    await page.waitForSelector(`${titleToggle}[aria-expanded="false"]`);
    await page.evaluate(() => window.scrollTo(0, 0));
    await snap("long");
    const longTop = await page.$eval(t("slide-image"), (el) => el.getBoundingClientRect().top);
    console.log("24 versions, long title, previous attempt failed", width, longTop);
    assert.ok(longTop < page.viewport().height);
    assert.doesNotMatch(await page.content(), /session_id|image_generate/u);
    await page.focus(titleToggle);
    await page.keyboard.press("Enter");
    await page.waitForSelector(`${titleToggle}[aria-expanded="true"]`);
    assert.equal(await page.$eval("h1", (el) => el.textContent), item.title);
    assert.ok(await page.$eval("h1", (el) => {
      const box = el.getBoundingClientRect();
      const text = el.querySelector("span").getBoundingClientRect();
      return getComputedStyle(el).maxHeight === "none" && text.top >= box.top && text.bottom <= box.bottom;
    }));
    if (await page.$("h1:focus")) await page.keyboard.press("Tab");
    await page.keyboard.press("Space");
    await page.waitForSelector(`${titleToggle}[aria-expanded="false"]:focus`);
    assert.equal(await page.$eval("h1", (el) => el.scrollTop), 0);
    if (width === 390) {
      Object.assign(item, { status: "running", title: "Вариант", error: null, current_id: null,
        original_id: null, versions: [], messages: [] });
      await page.reload();
      await page.waitForSelector(t("chat-input"));
      await page.focus(t("chat-input"));
      await page.keyboard.sendCharacter("До оригинала");
      assert.equal(await page.$(t("result-gallery")), null);
      Object.assign(item, { status: "ready", current_id: "v1", original_id: "v1", versions: [version(1)] });
      await page.waitForSelector(t("slide-image"));
      assert.equal(await page.$(`button${t("version-tab")}`), null);
      assert.equal(await page.$eval(t("version-tab"), (el) => el.tagName), "H2");
      await page.evaluate(() => window.scrollTo(0, 0));
      await snap("original");
      assert.ok(await sameRow());
      assert.equal(await page.$(".publication-versions"), null);
      assert.equal(await page.$(t("rebase-draft")), null);
      await page.click(t("send-message"));
      await page.waitForSelector(t("chat-message"));
      assert.equal(sends.at(-1).expected_version_id, "v1");
      assert.equal(sends.at(-1).text, "До оригинала");
      console.log("Draft before original →", sends.at(-1).expected_version_id);
    }
    assert.deepEqual(errors, []);
    console.log(`PASS creative ${width} ${out}`);
  } catch (e) {
    await snap("failure");
    throw e;
  } finally { conflict.resolve(); await page.close(); }
}
try {
  for (const width of [1366, 390, 1440, 320]) await check(width);
} finally { await browser.close(); }
