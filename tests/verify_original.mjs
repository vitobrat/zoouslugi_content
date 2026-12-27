/** Verify selection against offline view results, without starting Pi or a reader. */
import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import register from "../.pi/extensions/instagram-reference.ts";

const link = code => `https://www.instagram.com/reel/${code}/`;
const primary = link("display");
const alias = "https://instagram.com/p/display";
const second = link("alternative");
const third = link("still");
const empty = link("empty");
const web = "https://example.org/article";
const frame = {label:"1/1 2.0 с из 6.0 с", jpeg:"YQ=="};
const choice = {
  action:"select", input:primary, roles:["story"],
  observation:"На 2 с из-за прозрачной стенки видно, куда провалился мяч.",
  comparison:"Сохраним показ скрытого пути изнутри. В другом примере виден только результат.",
};
const ad = {source:second, offer:"Занятие", evidence:"Тренер показывает упражнение", action:"Записаться"};
const contribution = {source:second, roles:["visual"], observation:"На 2 с путь показан через стенку сбоку"};

async function exercise(group, purpose, extra) {
  process.env.PI_IDEA_REFERENCE_GROUP = group;
  process.env.PI_IDEA_REFERENCE_SLOT = "1";
  process.env.PI_STUDIO_MODE = "video";
  let turn, tool;
  register({
    on(name, fn) { if (name === "turn_start") turn = fn; },
    registerTool(value) { tool = value; },
    exec(_, args) {
      const [, , action, source] = args;
      const reply = data => ({code:0, stdout:JSON.stringify(data)});
      if (action === "web_search") return reply({results:[{url:web}]});
      if (action === "web_read") return reply({source, excerpt:"Background material"});
      if (action === "profile") return reply({profile:source, results:[alias, third].map(url => ({url}))});
      if (action === "compare") return reply({results:[{url:second}]});
      assert.equal(action, "view");
      const still = source === third;
      return reply({source, total_items:1, media:still ? "image" : "video",
        frames:source === empty ? [] : [still ? {...frame, label:"1/1"} : frame]});
    },
  });
  const call = async args => (await tool.execute("id", args, undefined, undefined, {cwd:process.cwd()})).details.audit;
  const fail = async changes => assert.equal((await call({...choice, ...changes})).status, "failed");
  turn();
  await call({action:"purpose", input:purpose});
  await call({action:"profile", input:"demo"});
  await call({action:"web_search", input:"background"});
  turn();
  for (const input of [primary, alias, second, empty]) await call({action:"view", input});
  await call({action:"web_read", input:web});
  turn();
  await fail({}); // Two posts, even with an alias, a cover, an article and an empty view.
  await call({action:"view", input:third});
  await fail({});
  turn();
  await fail({input:third}); // A photo has no timed video sample.
  await fail({input:second});
  await call({action:"search", input:"показывают сбоку"});
  await fail({input:second}); // Search has not yet reached the author.
  await fail({supporting:[{...contribution, source:alias}]});
  await fail({supporting:[{...contribution, source:web}]});
  await fail({supporting:[{...contribution, observation:" "}]});
  if (purpose === "advertising") {
    await fail({ads:[{...ad, source:primary}, {...ad, source:alias}]});
    await fail({ads:[{...ad, action:" "}]});
    await fail({ads:[{...ad, source:web}]});
  }
  turn();
  const audit = await call({...choice, ...extra});
  assert.equal(audit.status, "selected", JSON.stringify(audit));
  assert.equal(audit.source, extra.input ?? primary);
  assert.deepEqual(audit.compared.map(x => x.source), [primary, second, third].map(
    url => url === primary && extra.input === second ? alias : url));
  assert.deepEqual(audit.supporting.map(x => x.source), (extra.supporting ?? []).map(x => x.source));
  assert.deepEqual(audit.ads.map(x => x.source), (extra.ads ?? []).map(x => x.source === alias ? primary : x.source));
  assert.deepEqual(audit.roles, ["story"]);
}

for (const [purpose, extra] of [
  ["advertising", {}],
  ["advertising", {ads:[ad, {...ad, source:alias}]}],
  ["advertising", {supporting:[contribution]}],
  ["editorial", {input:second}],
]) {
  const group = mkdtempSync(join(tmpdir(), "original-"));
  try {
    await exercise(group, purpose, extra);
  } finally {
    rmSync(group, {recursive:true, force:true});
  }
}
console.log("One primary, separate research and contributions: OK");
