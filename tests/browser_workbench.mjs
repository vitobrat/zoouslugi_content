#!/usr/bin/env node
/** Run both complete UI journeys against independently migrated local stores. */
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { once } from "node:events";
import { access, mkdir, mkdtemp, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import puppeteer from "puppeteer-core";

const root = fileURLToPath(new URL("../", import.meta.url));
const python = path.join(root, ".venv/bin/python");
const timeout = 45_000;
const t = (id) => `[data-testid="${id}"]`;
const named = (role, name) => `::-p-aria([name="${name}"][role="${role}"])`;
const current = (n) => `${t("version-tab")}[data-number="${n}"][data-current="true"]`;
const slot = (n) => `${t("creative-tile")}[data-slot="${n}"]`;
const sha = (data) => createHash("sha256").update(data).digest("hex");

async function bounded(promise, message, ms = timeout) {
  let timer;
  try {
    return await Promise.race([promise, new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error(message)), ms);
    })]);
  } finally { clearTimeout(timer); }
}

async function startServer(dir) {
  const fixture = path.join(dir, "fixture");
  const proc = spawn(python, ["-u", "tests/browser_workbench_server.py", fixture], {
    cwd: root, stdio: ["pipe", "pipe", "inherit"],
    env: { ...process.env, PYTHONPATH: root, PI_LEGACY_READONLY: "1", PI_STUDIO_MIGRATIONS: "auto" },
  });
  // Consume the startup announcement from the socket-owning process, not a port probe.
  const lines = createInterface({ input: proc.stdout });
  const exited = once(proc, "exit");
  try {
    const [line] = await bounded(Promise.race([once(lines, "line"), exited.then(([code, signal]) => {
      throw new Error(`Fixture exited before startup: ${code ?? signal}`);
    })]), "Timed out starting browser fixture");
    const { origin, objects } = JSON.parse(line);
    assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/);
    return {
      origin, objects,
      release: (gate) => proc.stdin.write(String(gate)),
      ledger: async () => (await readFile(path.join(fixture, "dispatch.jsonl"), "utf8"))
        .trim().split("\n").map((row) => JSON.parse(row)),
      close: async () => {
        proc.stdin.end();
        try {
          const [code, signal] = await bounded(exited, "Fixture shutdown timed out", 10_000);
          assert.equal(code, 0, `Unexpected fixture exit: ${code ?? signal}`);
        } finally { if (proc.exitCode === null && !proc.signalCode) proc.kill("SIGKILL"); }
      },
    };
  } catch (error) {
    proc.kill("SIGKILL");
    throw error;
  } finally { lines.close(); }
}

async function waitText(page, selector, text) {
  await page.waitForFunction((s, value) =>
    [...document.querySelectorAll(s)].some((el) => el.textContent.includes(value)),
  {}, selector, text);
}

async function count(page, selector, n) {
  await page.waitForFunction((s, size) => document.querySelectorAll(s).length === size, {}, selector, n);
}

async function snapshot(page, dir, name, selector) {
  const el = await page.waitForSelector(selector, { visible: true });
  await el.scrollIntoView();
  const metrics = await page.evaluate(() => ({
    width: document.documentElement.clientWidth, content: document.documentElement.scrollWidth,
  }));
  assert.ok(metrics.content <= metrics.width + 1, `${name}: horizontal overflow ${JSON.stringify(metrics)}`);
  await page.screenshot({ path: path.join(dir, `${name}.png`) });
}

async function newGeneration(page, mode, text, ideas = 10) {
  await page.locator(named("link", "Новая генерация")).click();
  await page.locator(`label:has(${t(`mode-${mode}`)}) span`).click();
  assert.ok(await page.$eval(t(`mode-${mode}`), (input) => input.checked));
  await page.locator(t("brief-input")).fill(text);
  await page.locator(`form label:has(input[data-count="${ideas}"]) span`).click();
  assert.ok(await page.$eval(`form input[data-count="${ideas}"]`, (input) => input.checked));
  await page.waitForSelector(t("codex-model"));
  if (mode === "carousel") await page.locator(`${t("model-settings")} summary`).click();
  const choice = async () => page.$$eval(".wb-codex select", (items) => items.map((item) => item.value));
  if (mode === "carousel") {
    assert.deepEqual(await choice(), ["gpt-6.3-astra", "high"]);
    await page.select(t("codex-model"), "gpt-6.1-terra");
    await page.select(t("codex-thinking"), "off");
    assert.deepEqual(await choice(), ["gpt-6.1-terra", "off"]);
    await page.select(t("codex-model"), "gpt-6.3-astra");
    assert.deepEqual(await choice(), ["gpt-6.3-astra", "high"]);
    await page.select(t("codex-thinking"), "medium");
  }
  assert.deepEqual(await choice(), ["gpt-6.3-astra", "medium"]);
  await page.locator(t("submit-generation")).click();
  await waitText(page, t("ideas-progress"), `Готово ${ideas} из ${ideas}`);
  const saved = await page.evaluate(async () => (await fetch(`/api/v1${location.hash.slice(1)}`)).json());
  assert.deepEqual(saved.codex, { model: "gpt-6.3-astra", thinking: "medium" });
  assert.equal(saved.idea_count, ideas);
  assert.doesNotMatch(await page.$eval("main", (el) => el.textContent), /gpt-6\.3-astra|medium/u);
  assert.equal(await page.$$eval(t("idea-row"), (rows) => new Set(rows.map((r) => r.href)).size), ideas);
  await waitText(page, t("generation-page"), text);
  const generation = page.url();
  await page.locator(`${t("idea-row")}[data-slot="3"]`).click();
  await waitText(page, "h1", text);
  const idea = page.url();
  assert.notEqual(generation, idea);
  return { generation, idea };
}

async function orderBatch(page, note, creatives = 4) {
  await page.locator(t("batch-note")).fill(note);
  await page.locator(`.wb-order label:has(input[data-count="${creatives}"]) span`).click();
  assert.ok(await page.$eval(`.wb-order input[data-count="${creatives}"]`, (input) => input.checked));
  await page.locator(t("generate-batch")).click();
  await count(page, t("creative-tile"), creatives);
  assert.equal(await page.$$eval(t("open-creative"), (links) => new Set(links.map((a) => a.href)).size), creatives);
  await waitText(page, t("batch"), note);
}

async function send(page, text) {
  await page.locator(t("chat-input")).fill(text);
  await page.locator(named("button", "Отправить")).click();
  await waitText(page, t("chat-message"), text);
}

async function download(page, session, dir, label, extension) {
  const link = `${t("result-gallery")} a[download]`;
  const url = await page.$eval(link, (el) => el.href);
  let guid;
  let filename;
  let onStart;
  let onProgress;
  const complete = new Promise((resolve, reject) => {
    onStart = (event) => {
      if (event.url === url) { guid = event.guid; filename = event.suggestedFilename; }
    };
    onProgress = (event) => {
      if (!guid || event.guid !== guid) return;
      if (event.state === "completed") resolve();
      if (event.state === "canceled") reject(new Error(`Download canceled: ${label}`));
    };
    session.on("Browser.downloadWillBegin", onStart);
    session.on("Browser.downloadProgress", onProgress);
  });
  try {
    await bounded(Promise.all([page.locator(link).click(), complete]), `No completed browser download: ${label}`);
  } finally {
    session.off("Browser.downloadWillBegin", onStart);
    session.off("Browser.downloadProgress", onProgress);
  }
  assert.ok(filename.toLowerCase().endsWith(extension));
  const file = path.join(dir, "downloads", guid);
  const bytes = await readFile(file);
  assert.ok(bytes.length > 0);
  return { file, bytes, digest: sha(bytes) };
}

function inspectZip(file) {
  const script = [
    "import hashlib, json, sys, zipfile",
    "with zipfile.ZipFile(sys.argv[1]) as z:",
    "    assert z.testzip() is None",
    "    print(json.dumps({\"names\":z.namelist(), \"caption\":z.read(\"Подпись.txt\").decode(),",
    "        \"png\":[hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist() if n.endswith(\".png\")]}))",
  ].join("\n");
  return JSON.parse(execFileSync(python, ["-c", script, file], { encoding: "utf8" }));
}

async function inspectSlide(page, number) {
  const selector = `${t("slide-image")}[alt="Карточка ${number} из 2"]`;
  await page.waitForFunction((s) => {
    const img = document.querySelector(s);
    return img?.complete && img.naturalWidth > 0 && img.naturalHeight > 0;
  }, {}, selector);
  // Compare the served image actually selected in the UI with the downloaded ZIP member.
  return page.$eval(selector, async (img) => {
    const response = await fetch(img.currentSrc);
    if (!response.ok) throw new Error(`PNG returned ${response.status}`);
    const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", await response.arrayBuffer()));
    return Array.from(digest, (byte) => byte.toString(16).padStart(2, "0")).join("");
  });
}

async function inspectVideo(page) {
  const selector = t("result-video");
  await page.waitForFunction((s) => {
    const v = document.querySelector(s);
    return v?.controls && v.videoWidth > 0 && Number.isFinite(v.duration) && v.duration > 0;
  }, {}, selector);
  await page.$eval(selector, (v) => v.play());
  await page.waitForFunction((s) => document.querySelector(s).currentTime > 0.1, {}, selector);
  const media = await page.$eval(selector, async (v) => {
    v.pause();
    const target = v.duration * (v.currentTime < v.duration / 2 ? 0.75 : 0.25);
    const sought = new Promise((resolve) => v.addEventListener("seeked", resolve, { once: true }));
    v.currentTime = target;
    await sought;
    return { target, at: v.currentTime, duration: v.duration, width: v.videoWidth, height: v.videoHeight };
  });
  assert.ok(Math.abs(media.at - media.target) < 0.1);
  return media;
}

async function carouselJourney(page, server, session, dir, width) {
  const brief = `Привлечь специалистов для животных, чтобы они регистрировались и находили клиентов. Карусель ${width}`;
  const note = "Оставь маскота";
  const early = "Замени заголовок обложки";
  const question = "Сколько карточек в этом исполнении?";
  const edit = "Измени финальную карточку";
  const { generation, idea } = await newGeneration(page, "carousel", brief);
  await page.waitForSelector(".wb-reference a", { visible: true });
  await waitText(page, ".wb-reference", "Сюжет · Визуальная подача");
  await waitText(page, ".wb-reference", "Язык и реплики");
  assert.deepEqual(await page.$$eval(".wb-reference a", links => links.map(a => a.href)),
    ["https://example.org/story", "https://example.org/words"]);
  await snapshot(page, dir, "idea-sources", ".wb-reference");
  assert.doesNotMatch(await page.$eval("main", (el) => el.textContent), /Вопрос в начале|Короткий ответ вместо пояснения|придумали новый финал/u);
  await orderBatch(page, note);
  await count(page, `${t("creative-tile")}[data-status="ready"]`, 3);
  await snapshot(page, dir, "carousel-batch", t("batch"));
  await page.locator(`${slot(2)} a${t("open-creative")}`).click();
  await waitText(page, "h2", "Готовим оригинал");
  const creative = page.url();
  await send(page, early);
  await page.reload({ waitUntil: "domcontentloaded" });
  await waitText(page, t("chat-message"), early);
  await waitText(page, t("chat-message"), "Применим после готовности оригинала");
  assert.equal(await page.$(t("result-gallery")), null);
  await snapshot(page, dir, "pending-chat", t("creative-chat"));
  server.release(1);
  await page.waitForSelector(current(1));
  await waitText(page, t("version-description"), note);
  const originalCaption = await page.$eval(t("version-description"), (el) => el.textContent);
  const sizes = await page.$$eval(".wb-caption p, .wb-thread p, .wb-chat textarea", (nodes) =>
    nodes.map((node) => parseFloat(getComputedStyle(node).fontSize)));
  assert.ok(sizes.length >= 3 && sizes.every((size) => size >= 24.75), JSON.stringify(sizes));
  assert.ok(!originalCaption.includes(early));
  const first = await inspectSlide(page, 1);
  await page.locator(named("button", "Следующая карточка")).click();
  const second = await inspectSlide(page, 2);
  assert.notEqual(first, second);
  await snapshot(page, dir, "carousel-original", t("slide-image"));
  const original = await download(page, session, dir, "original ZIP", ".zip");
  const zip = inspectZip(original.file);
  assert.deepEqual(zip.names, ["01.png", "02.png", "Подпись.txt"]);
  assert.deepEqual(zip.png, [first, second]);
  assert.equal(zip.caption, originalCaption);

  server.release(2);
  await page.waitForSelector(current(2));
  await waitText(page, t("version-description"), early);
  const revisedCover = await inspectSlide(page, 1);
  assert.notEqual(revisedCover, first);
  await send(page, question);
  await waitText(page, t("chat-message"), `Ответ: ${question}`);
  assert.equal(await page.$$eval(t("version-tab"), (els) => els.length), 2);
  await send(page, edit);
  await page.waitForSelector(current(3));
  await waitText(page, t("version-description"), edit);
  const changed = await download(page, session, dir, "edited ZIP", ".zip");
  assert.notEqual(changed.digest, original.digest);
  const changedZip = inspectZip(changed.file);
  assert.ok(changedZip.caption.includes(edit));
  assert.equal(changedZip.png[0], revisedCover);
  assert.notEqual(changedZip.png[1], second);
  const beforeRestore = await server.ledger();
  await page.locator(named("button", "Вернуться к оригиналу")).click();
  await page.waitForSelector(current(1));
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.waitForSelector(`${current(1)}[aria-pressed="true"]`);
  assert.equal(page.url(), creative);
  const restored = await download(page, session, dir, "restored ZIP", ".zip");
  assert.equal(restored.digest, original.digest);
  assert.deepEqual(await server.ledger(), beforeRestore);
  await page.locator(`${t("version-tab")}[data-number="3"]`).click();
  await waitText(page, t("version-description"), edit);
  assert.notEqual(await page.$(current(1)), null);
  await waitText(page, t("chat-message"), `Ответ: ${question}`);
  await page.locator(named("link", "К идее")).click();
  await count(page, `${t("creative-tile")}[data-status="ready"]`, 4);
  assert.equal(page.url(), idea);
  await page.goBack();
  await page.waitForSelector(current(1));
  assert.equal(page.url(), creative);
  await page.locator(named("link", "Генерации")).click();
  await count(page, t("generation-row"), 1);
  return { brief, generation, idea, creative, original: original.digest, edited: changed.digest };
}

async function videoJourney(page, session, dir, width) {
  const brief = `Показать регистрацию специалистов. Видеобриф ${width}`;
  const { generation, idea } = await newGeneration(page, "video", brief, 3);
  await page.waitForSelector(".wb-reference a", { visible: true });
  const reference = await page.evaluate(async () => (await (await fetch(`/api/v1${location.hash.slice(1)}`)).json()).original_reference);
  assert.match(reference.adaptation, /придумали новый финал/u);
  assert.doesNotMatch(await page.$eval("main", (el) => el.textContent), /придумали новый финал|Вопрос в начале/u);
  await count(page, ".wb-reference a", 1);
  assert.equal(await page.$eval(".wb-reference a", (link) => link.href), "https://example.org/story");
  await orderBatch(page, "Покажи финальный кадр", 2);
  await count(page, `${t("creative-tile")}[data-status="ready"]`, 2);
  await page.locator(`${slot(2)} a${t("open-creative")}`).click();
  await waitText(page, "h3", "Описание видео");
  const creative = page.url();
  const media = await bounded(inspectVideo(page), "Browser did not play or seek the MP4");
  await snapshot(page, dir, "video-player", t("result-video"));
  const mp4 = await download(page, session, dir, "video MP4", ".mp4");
  assert.equal(mp4.bytes.subarray(4, 8).toString(), "ftyp");
  // Read the same URL that the native player decoded, independently of Chrome's download path.
  const playerUrl = await page.$eval(t("result-video"), (v) => v.currentSrc);
  const response = await fetch(playerUrl);
  assert.equal(response.status, 200);
  assert.equal(sha(Buffer.from(await response.arrayBuffer())), mp4.digest);
  await page.locator(named("link", "Генерации")).click();
  await count(page, t("generation-row"), 2);
  return { brief, generation, idea, creative, ...media, mp4: mp4.digest };
}

async function run(width, artifacts, browser) {
  const dir = path.join(artifacts, String(width));
  const downloads = path.join(dir, "downloads");
  await mkdir(downloads, { recursive: true });
  const server = await startServer(dir);
  let page;
  let session;
  try {
    page = await browser.newPage();
    page.setDefaultTimeout(timeout);
    await page.setViewport({ width, height: width === 390 ? 844 : 960, deviceScaleFactor: 1 });
    const errors = [];
    page.on("pageerror", (e) => errors.push(String(e)));
    page.on("response", (r) => {
      if (r.url().startsWith(`${server.origin}/api/`) && r.status() >= 400) errors.push(`${r.status()} ${r.url()}`);
    });
    session = await browser.target().createCDPSession();
    await session.send("Browser.setDownloadBehavior", {
      behavior: "allowAndName", downloadPath: downloads, eventsEnabled: true,
    });
    await page.goto(server.origin, { waitUntil: "domcontentloaded" });
    await waitText(page, "h3", "С чего начнём?");
    await page.waitForFunction(() => document.querySelector(".brand-link img")?.naturalWidth > 0);
    assert.equal(await page.$("header select"), null);
    assert.equal(await page.$eval("html", (el) => getComputedStyle(el).fontSize), "20px");
    assert.equal(await page.$("header a[href=\"#/requests\"]"), null);
    const carousel = await carouselJourney(page, server, session, dir, width);
    const video = await videoJourney(page, session, dir, width);
    await page.reload({ waitUntil: "domcontentloaded" });
    await count(page, t("generation-row"), 2);
    const rows = await page.$$eval(t("generation-row"), (links) => links.map((a) => [a.href, a.textContent]));
    assert.deepEqual(rows.map(([url]) => url), [video.generation, carousel.generation]);
    await snapshot(page, dir, "history", t("generation-library"));
    for (const result of [carousel, video]) {
      await page.locator(`a[href="${new URL(result.generation).hash}"]`).click();
      await waitText(page, t("generation-page"), result.brief);
      await page.locator(`${t("idea-row")}[data-slot="3"]`).click();
      await count(page, `${t("creative-tile")}[data-status="ready"]`, result === video ? 2 : 4);
      await page.locator(named("link", "Генерации")).click();
      await count(page, t("generation-row"), 2);
    }
    const calls = await server.ledger();
    const totals = {};
    for (const { kind } of calls) totals[kind] = (totals[kind] ?? 0) + 1;
    assert.deepEqual(totals, { idea: 13, creative: 6, chat: 3 });
    assert.equal(new Set(calls.map((j) => j.id)).size, calls.length);
    assert.deepEqual(errors, []);
    await writeFile(path.join(dir, "report.json"), JSON.stringify({
      width, objects: server.objects, carousel, video, dispatch: totals,
    }, null, 2));
    console.log(`PASS ${width}px (${server.objects}): ${dir}`);
  } catch (error) {
    if (page) {
      await page.screenshot({ path: path.join(dir, "failure.png") }).catch(() => {});
      await writeFile(path.join(dir, "failure.txt"), `${page.url()}\n${await page.$eval("body", (e) => e.innerText).catch(() => "")}`);
    }
    throw error;
  } finally {
    try { await session?.detach(); await page?.close(); } finally { await server.close(); }
  }
}

await access(path.join(root, "frontend/dist/index.html"));
const manifest = JSON.parse(await readFile(path.join(root, ".runtime/browser.json"), "utf8"));
const artifacts = await mkdtemp("/tmp/opencode/pi-workbench-browser-");
console.log(`Browser workbench evidence: ${artifacts}`);
const browser = await puppeteer.launch({
  executablePath: path.join(root, manifest.relativePath), headless: true,
  args: ["--disable-dev-shm-usage", ...(process.getuid?.() === 0 || process.env.PI_TEST_NO_SANDBOX === "1" ? ["--no-sandbox"] : [])],
});
try {
  for (const width of [390, 1440]) await run(width, artifacts, browser);
} finally {
  await browser.close();
}
