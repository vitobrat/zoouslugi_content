/** Exercise the real tool with a recording stub instead of child processes. */
import assert from "node:assert/strict";
import register from "../.pi/extensions/instagram-reference.ts";

const hidden = [
  "https://zoouslugi.com/",
  "https://my.zoouslugi.com/auth/",
  "https://A.B.ZooUslugi.Com.:443/",
  "https://www.zoouslugi。com/",
  "https://zoo\u00aduslugi.com/",
  "https://example.org/https://zoouslugi.com/services",
  "https://example.org/?next=https%3A%2F%2Fmy.zoo%75slugi%2Ecom",
  "https://example.org/?next=https%253A%252F%252Fzoouslugi%252Ecom",
  "https://r.jina.ai/https://example.org/story",
];
const reel = "https://www.instagram.com/reel/demo/";
const article = "https://example.org/story";

for (const grouped of [true, false]) {
  if (grouped) process.env.PI_IDEA_REFERENCE_GROUP = "offline";
  else delete process.env.PI_IDEA_REFERENCE_GROUP;
  const calls = [];
  let turn, tool;
  register({
    on(name, fn) { if (name === "turn_start") turn = fn; },
    registerTool(value) { tool = value; },
    exec(_, args) {
      calls.push(args);
      const response = args[2] === "web_search"
        ? {results:[...hidden, reel, article].map(url => ({url}))}
        : {source:args[3], excerpt:"Local sample", frames:[]};
      return {code:0, stdout:JSON.stringify(response)};
    },
  });
  const run = async (action, input) => {
    const reply = await tool.execute("id", {action, input, question:"Что видно?"}, undefined,
      undefined, {cwd:process.cwd()});
    return reply.details.audit;
  };
  turn();
  if (grouped) {
    await run("purpose", "editorial");
    turn();
    assert.equal((await run("web_read", hidden[0])).status, "failed");
    assert.equal(calls.length, 0);
    await run("web_search", "видео с питомцем");
    turn();
  }
  const before = calls.length;
  for (const url of hidden) {
    for (const action of grouped ? ["inspect", "web_read", "view", "profile", "web_search", "search"] : ["view", "search"]) {
      const result = await run(action, url);
      assert.equal(result.status, "failed", `${action} ${url}`);
      if (action === "inspect") assert.equal(result.browser.opened, false);
    }
  }
  assert.equal(calls.length, before);
  assert.equal((await run("view", reel)).status, "returned");
  if (grouped) {
    assert.equal((await run("web_read", reel)).status, "failed");
    assert.equal((await run("web_read", article)).status, "returned");
  }
  assert.equal(calls.length - before, grouped ? 2 : 1);
  console.log("Blocked before exec:", hidden.length * (grouped ? 6 : 2), "grouped:", grouped);
}
