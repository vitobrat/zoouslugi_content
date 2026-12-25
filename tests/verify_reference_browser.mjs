/** Verify the worker's real offline Chromium against small public-page fixtures. */
import assert from "node:assert/strict";
import {inspect, usableAddress} from "../pi_runtime/reference_browser.mjs";

const source = "https://www.instagram.com/p/fixture/";
const fixture = html => (_url, info) => async request => {
  if (request.resourceType() !== "document") return request.abort();
  info.opened = true;
  return request.respond({status:200, contentType:"text/html; charset=utf-8", body:html});
};
for (const ip of ["127.0.0.1", "169.254.169.254", "172.20.1.3", "192.168.9.9", "198.19.1.1", "::1"])
  assert.equal(usableAddress("example.org", ip), false);
assert.equal(usableAddress("www.instagram.com", "10.0.0.1"), false);
assert.equal(usableAddress("example.org", "93.184.216.34"), true);

const image = color => "data:image/svg+xml;base64," +
  Buffer.from(`<svg xmlns="http://www.w3.org/2000/svg" width="500" height="400">
    <rect width="100%" height="100%" fill="${color}"/></svg>`).toString("base64");
const post = `<main><img src="${image("green")}">
  <button aria-label="Next" style="position:absolute;top:200px;left:480px"
    onclick="document.querySelector(&quot;img&quot;).src=&quot;${image("yellow")}&quot;;this.remove()">→</button>
  <div><a><span dir="auto">PrivateHandle</span></a><span dir="auto">Ответ @PrivateHandle отличный</span>
    <button>Reply</button></div></main>`;
const slides = await inspect(source, fixture(post));
assert.equal(slides.browser.outcome, "partial");
assert.equal(slides.frames.length, 2);
assert.notEqual(slides.frames[0].jpeg, slides.frames[1].jpeg);
assert.deepEqual(slides.replies, ["Ответ … отличный"]);
const dialog = await inspect(source, fixture(post + "<div role=dialog>Decline optional cookies</div>"));
assert.deepEqual(dialog.frames, []);
assert.deepEqual(dialog.replies, slides.replies);
const denied = await inspect(source, fixture("<title>Verify you are human</title>" + post));
assert.equal(denied.browser.outcome, "blocked");
assert.ok(denied.error && !denied.frames);
const article = await inspect("https://example.org/article", fixture(
  `<article style="height:1000px">${"Текст публикации. ".repeat(20)}
    <div id="comments">PrivateHandle</div><script>document.body.innerText="lost"</script></article>`));
assert.equal(article.frames.length, 2);
assert.ok(article.excerpt.includes("Текст") && !article.excerpt.includes("PrivateHandle"));
console.log("Passed: address filters, carousel, comments, cookie dialog, access challenge, static article");
