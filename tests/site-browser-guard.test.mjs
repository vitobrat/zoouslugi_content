/** Test the intercepted document and image paths without DNS or a browser. */
import assert from "node:assert/strict";
import {reader} from "../pi_runtime/reference_browser.mjs";

const lookups = [];
const resolve = async host => {
  lookups.push(host);
  return [];
};
async function intercept(url, type) {
  const target = new URL(type === "document" ? url : "https://example.org/");
  const serve = reader(target, {}, resolve);
  const result = await serve({
    method: () => "GET", frame: () => ({parentFrame: () => null}), url: () => url,
    resourceType: () => type, abort: () => "aborted",
  });
  assert.equal(result, "aborted");
}

for (const url of [
  "https://zoouslugi.com/", "https://a.My.Zoouslugi.COM/image", "https://z%6Fouslugi.com/",
  "https://ｚoouslugi。com/", "https://example.org/?q=%257Aoouslugi%252ecom",
  "https://example.org/https%3A%2F%2Fzoouslugi%2Ecom/", "https://r.jina.ai/https://example.org/",
]) {
  await intercept(url, "document");
  await intercept(url, "image");
}
assert.deepEqual(lookups, []);
await intercept("https://www.instagram.com/reel/DhDI0XcIDYG/", "document");
await intercept("https://cdn.example.org/p.jpg", "image");
assert.deepEqual(lookups, ["www.instagram.com", "cdn.example.org"]);
