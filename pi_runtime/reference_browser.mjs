/** Render shortlisted public material in an offline, disposable Chromium namespace. */
import {resolve4} from "node:dns/promises";
import {existsSync, readFileSync} from "node:fs";
import {get} from "node:https";
import {BlockList, isIP} from "node:net";
import {dirname, resolve} from "node:path";
import {pathToFileURL} from "node:url";
import puppeteer from "puppeteer-core";

const denied = new BlockList();
for (const subnet of ["0.0.0.0/8","10.0.0.0/8","100.64.0.0/10","127.0.0.0/8","169.254.0.0/16",
  "172.16.0.0/12","192.0.0.0/24","192.0.2.0/24","192.88.99.0/24","192.168.0.0/16",
  "198.18.0.0/15","198.51.100.0/24","203.0.113.0/24","224.0.0.0/3"]) {
  const [ip, bits] = subnet.split("/");
  denied.addSubnet(ip, Number(bits));
}
const instagram = host => ["instagram.com","www.instagram.com"].includes(host);
const instagramAsset = host => /\.(?:cdninstagram\.com|fbcdn\.net|instagram\.com)$/.test(host);

/** Some local DNS proxies use synthetic addresses for the known media sites. */
export function usableAddress(host, ip) {
  return isIP(ip) === 4 && (!denied.check(ip) || (ip.startsWith("198.19.") &&
    (instagram(host) || instagramAsset(host) || host === "t-j.ru" || host.endsWith(".t-j.ru"))));
}

/** Check the canonical host and encoded destinations before DNS, including images. */
function offlineOnly(value) {
  for (let i = 0; i < 5; i++) {
    value = value.normalize("NFKC").toLowerCase().replaceAll("。", ".")
      .replace(/[\s\x00-\x1f\u00ad\u200b-\u200d\ufeff]/g, "");
    if (value.includes("zoouslugi.com") || value.includes("jina.ai")) return true;
    if (!/%[0-9a-f]{2}/.test(value)) return false;
    try { value = decodeURIComponent(value); } catch { return true; }
  }
  return true;
}

function publicUrl(url) {
  return !offlineOnly(url.href) && url.protocol === "https:" && !url.port && !url.username && !url.password &&
    /^(?:[a-z0-9-]+\.)+[a-z]{2,63}$/.test(url.hostname) &&
    !/\.(?:local|internal|localhost|home|lan|test|invalid)$/.test(url.hostname);
}

/** Only fetch the chosen document and its display resources. Never forward cookies or auth. */
export function reader(target, info, resolveHost = resolve4) {
  const pins = new Map();
  const ig = instagram(target.hostname);
  let bytes = 0, requests = 0, documents = 0;
  return async request => {
    const url = new URL(request.url());
    const type = request.resourceType();
    const doc = type === "document";
    if (request.method() !== "GET" || !publicUrl(url) || !request.frame() || request.frame().parentFrame())
      return request.abort();
    if (doc) {
      if (url.origin !== target.origin || url.pathname !== target.pathname ||
          url.search !== target.search || documents++) return request.abort();
    } else {
      if (!["stylesheet","image", ...(ig ? ["script"] : [])].includes(type)) return request.abort();
      if (url.hostname !== target.hostname && !(ig && instagramAsset(url.hostname)) &&
          !(target.hostname === "t-j.ru" && url.hostname.endsWith(".t-j.ru")) &&
          !(type === "image" && !ig)) return request.abort();
    }
    if (info.outcome === "blocked" || ++requests > 180 || bytes > 40 * 1024 ** 2) return request.abort();
    if (!pins.has(url.hostname)) pins.set(url.hostname, resolveHost(url.hostname));
    const addresses = await pins.get(url.hostname);
    if (!addresses.length || !addresses.every(ip => usableAddress(url.hostname, ip))) return request.abort();
    if (info.outcome === "blocked") return request.abort();
    const headers = {"user-agent":"PiStudio/1.0 (public reference reader)",
      accept:doc ? "text/html" : request.headers().accept ?? "*/*"};
    const response = await new Promise((ok, fail) => {
      get(url, {family:4, agent:false, headers, signal:AbortSignal.timeout(10000),
        lookup:(_host, _opts, done) => done(null, addresses[0], 4)}, ok).on("error", fail);
    });
    const status = response.statusCode;
    if (doc) {
      info.http = status;
      info.opened = true;
    }
    if (status === 429 || (doc && ([401,403].includes(status) ||
      /accounts\/login|challenge|captcha|checkpoint/i.test(response.headers.location ?? "")))) info.outcome = "blocked";
    if (status !== 200 || (doc && !/^text\/html/i.test(response.headers["content-type"] ?? ""))) {
      response.destroy();
      return request.abort();
    }
    const chunks = [];
    let size = 0;
    for await (const chunk of response) {
      bytes += chunk.length;
      size += chunk.length;
      if (size > 8 * 1024 ** 2 || bytes > 40 * 1024 ** 2) return request.abort();
      chunks.push(chunk);
    }
    return request.respond({status, contentType:response.headers["content-type"],
      headers:{"access-control-allow-origin":"*"}, body:Buffer.concat(chunks)});
  };
}

async function launch() {
  const chrome = resolve(JSON.parse(readFileSync(".runtime/browser.json")).relativePath);
  const bindings = ["/lib","/lib64","/usr/lib","/usr/share/fonts","/usr/share/fontconfig","/etc/fonts",
    "/etc/ld.so.cache"].filter(p => existsSync(p)).flatMap(p => ["--ro-bind",p,p]);
  return puppeteer.launch({
    executablePath:existsSync("/usr/bin/bwrap") ? "/usr/bin/bwrap" : resolve(".runtime/bubblewrap/usr/bin/bwrap"),
    timeout:7500, pipe:true, ignoreDefaultArgs:true, env:{HOME:"/tmp", LANG:"C.UTF-8", PATH:"/usr/bin"},
    args:["--die-with-parent","--unshare-all",...bindings,"--ro-bind",dirname(chrome),"/chrome",
      "--proc","/proc","--dev","/dev","--size","536870912","--tmpfs","/tmp","--chdir","/tmp","--",
      "/chrome/chrome","--headless","--no-sandbox","--disable-gpu","--disable-background-networking",
      "--disable-extensions","--no-first-run","--user-data-dir=/tmp/guest","--remote-debugging-pipe","about:blank"],
  });
}

async function screenshot(page, clip, label) {
  const jpeg = await page.screenshot({clip, type:"jpeg", quality:70, encoding:"base64"});
  return {label, jpeg};
}

async function post(page, info) {
  await page.waitForSelector("article img,main img,article video,main video", {timeout:8500});
  // The dialog, post and replies are mounted separately during hydration.
  await page.waitForFunction(() => [...document.querySelectorAll("button,[role=button]")]
    .some(el => /^(Reply|Ответить)$/.test(el.innerText?.trim())), {timeout:2000}).catch(() => {});
  const cookies = await page.evaluate(() => [...document.querySelectorAll("[role=dialog]")]
    .some(el => /Decline optional cookies|Отклонить необязательные файлы cookie/i.test(el.innerText)));
  if (!cookies) {
    const dismiss = await page.waitForSelector("[role=dialog] [aria-label=Close],[role=dialog] [aria-label=Закрыть]",
      {visible:true, timeout:1600}).catch(() => null);
    if (dismiss) {
      await dismiss.click();
      await page.waitForSelector("[role=dialog]", {hidden:true, timeout:2500}).catch(() => {});
    }
  }
  if (!cookies && await page.$("[role=dialog]")) {
    info.outcome = "blocked";
    throw Error("dialog");
  }
  const replies = await page.evaluate(() => {
    const comments = new Set();
    for (const button of document.querySelectorAll("main button,main [role=button],article button,article [role=button]")) {
      if (!/^(Reply|Ответить)$/.test(button.innerText?.trim())) continue;
      let box = button.parentElement;
      for (let i=0; box && i<6; i++,box=box.parentElement) {
        if (box.querySelectorAll("time").length > 1) break;
        const parts = [...box.querySelectorAll("span[dir=auto]")].filter(s =>
          s.getClientRects().length && !s.closest("a,button,[role=button],time") &&
          !s.querySelector("a,button,time,span[dir=auto]"));
        const text = parts.map(s => s.innerText.trim()).find(s => s.length>8 && !/likes?$|отмет.*нравится/i.test(s));
        if (text) {
          comments.add(text.replace(/\S*@[\w.]+|https?:\/\/\S+|\+?\d[\d\s()-]{7,}\d/g,"…").slice(0,320));
          break;
        }
      }
    }
    return [...comments].slice(0,12);
  });
  const frames = [];
  if (cookies) {
    info.coverage = "Окно cookies закрывает кадры. Доступны только фрагменты обсуждения из публичного текста страницы.";
    return {frames, replies};
  }
  let first, previous;
  const seen = new Set();
  for (let index=1; index<=20; index++) {
    const handle = await page.waitForFunction(({prev, first}) => {
      if (document.querySelector("[role=dialog]")) return;
      for (const media of document.querySelectorAll("article img,article video,main img,main video")) {
        const r = media.getBoundingClientRect();
        if (r.width < 350 || r.height < 170 || r.y<0 || r.bottom>innerHeight || !media.currentSrc ||
            r.x<0 || r.right>innerWidth || (first && (Math.abs(first.x-r.x)>2 || Math.abs(first.y-r.y)>2)) ||
            media.currentSrc === prev || !(media.naturalWidth || media.videoWidth) ||
            !document.elementsFromPoint(r.x+r.width/2,r.y+r.height/2).includes(media)) continue;
        return {src:media.currentSrc, clip:{x:r.x,y:r.y,width:r.width,height:r.height}};
      }
    }, {timeout:3000}, {prev:previous,first}).catch(() => null);
    if (!handle) break;
    const {src,clip} = await handle.jsonValue();
    if (seen.has(src)) break;
    seen.add(src);
    previous = src;
    first ??= clip;
    frames.push(await screenshot(page,clip,`Instagram · ${index}`));
    const next = await page.$("article [aria-label=Next],main [aria-label=Next],article [aria-label=Далее],main [aria-label=Далее]");
    if (!next || index === 20 || info.outcome === "blocked") break;
    const point = await next.boundingBox();
    if (!point || point.x<clip.x+clip.width*0.75 || point.x>clip.x+clip.width ||
        Math.abs(point.y+point.height/2-clip.y-clip.height/2)>70) break;
    await next.click();
  }
  info.coverage = "Только загруженные кадры и доступные фрагменты обсуждения, без звука.";
  return {frames, replies};
}

async function article(page, info) {
  const article = await page.$("article") ?? await page.$("main");
  if (!article) throw Error("missing_article");
  const excerpt = await article.evaluate(el => {
    for (const node of el.querySelectorAll("form,aside,nav,footer,[id*=comment i],[class*=comment i],[role=dialog]"))
      node.remove();
    return el.innerText.trim().slice(0,4500);
  });
  const box = await article.boundingBox();
  if (!box || box.width<150 || box.height<150 || excerpt.length<120) throw Error("empty_article");
  const width = Math.min(1150,box.width);
  const frames = [];
  const pages = Math.ceil(box.height/850);
  for (const index of new Set([0, Math.floor(pages/2),pages-1])) {
    const y = box.y+index*850;
    const clip = {x:Math.max(0, box.x), y:Math.max(0,y), width, height:Math.min(850,box.height-index*850)};
    frames.push(await screenshot(page,clip,`Фрагмент ${index+1}/${pages}`));
  }
  info.coverage = "Фрагменты статьи, не вся страница.";
  return {frames, excerpt};
}

/** Browser processes have no network. The host supplies only checked HTTPS responses. */
export async function inspect(source, transport = reader) {
  const target = new URL(source);
  const info = {opened:false, outcome:"unavailable"};
  let browser;
  let stage = "launch";
  try {
    if (!publicUrl(target)) throw Error("bad_url");
    browser = await launch();
    const page = await browser.newPage();
    page.setDefaultTimeout(4500);
    await page.setViewport({width:1420,height:940});
    const ig = instagram(target.hostname);
    await page.setJavaScriptEnabled(ig);
    await page.setRequestInterception(true);
    const serve = transport(target,info);
    page.on("request", r => serve(r).catch(() => r.abort().catch(() => {})));
    stage = "navigation";
    await page.goto(source,{waitUntil:"networkidle2",timeout:20000});
    const challenge = () => page.evaluate(() => /captcha|verify you are human|подтвердите, что вы|unusual traffic|just a moment|введите код|войти, чтобы продолжить|log in to continue|too many requests|проверка браузера/i
      .test(document.title + " " + document.body.innerText.slice(0,450)));
    if (info.outcome === "blocked" || await challenge()) {
      info.outcome = "blocked";
      throw Error("blocked");
    }
    stage = ig ? "post" : "article";
    let result;
    try {
      result = ig ? await post(page, info) : await article(page, info);
    } finally {
      if (await challenge().catch(() => false)) info.outcome = "blocked";
    }
    if (info.outcome === "blocked") throw Error("blocked");
    stage = "empty";
    if (!result.frames.length && !result.replies?.length) throw Error("empty");
    info.outcome = "partial";
    return {source, browser:info, ...result};
  } catch (error) {
    info.stage = stage;
    info.timeout = error.name === "TimeoutError";
    return {browser:info, error:info.outcome === "blocked" ? "Сайт ограничил доступ. Не повторяй просмотр."
      : "В браузере нет подтверждённых материалов. Используй обычное превью."};
  } finally {
    await browser?.close();
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href)
  console.log(JSON.stringify(await inspect(process.argv[2])));
