import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { mkdtemp, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { generateCodexImage } from "../.pi/lib/codex-image.mjs";

async function checkThreadPolicy(t, policy) {
  const dir = await mkdtemp(join(tmpdir(), "pi-image-test-"));
  t.after(() => rm(dir, { recursive: true, force: true }));
  const original = {CODEX_HOME: process.env.CODEX_HOME, PI_STUDIO_IMAGE_DIR: process.env.PI_STUDIO_IMAGE_DIR,
    PI_EPHEMERAL_CODEX_IMAGES: process.env.PI_EPHEMERAL_CODEX_IMAGES};
  t.after(() => { for (const [k,v] of Object.entries(original)) {
    if (v === undefined) delete process.env[k]; else process.env[k] = v;
  } });
  process.env.CODEX_HOME = dir;
  process.env.PI_STUDIO_IMAGE_DIR = join(dir, "output");
  if (policy === "local") delete process.env.PI_EPHEMERAL_CODEX_IMAGES;
  else process.env.PI_EPHEMERAL_CODEX_IMAGES = "1";
  const id = randomUUID(), ref = join(dir, "input.png");
  const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=", "base64");
  await writeFile(ref, png);
  if (policy === "copy-error") await writeFile(process.env.PI_STUDIO_IMAGE_DIR, "occupied");
  const sub = join(dir, "generated_images", id);
  const source = join(sub, "img_call.png");
  const sibling = join(dir, "generated_images", randomUUID());
  await mkdir(sibling, {recursive:true});
  await writeFile(join(sibling, "keep.png"), png);
  if (policy === "existing") {
    await mkdir(sub);
    await writeFile(source, png);
  }
  const exec = async (_cmd, args) => {
    if (args.includes("login")) return {code:0, stdout:"", stderr:"Logged in using ChatGPT\n"};
    assert.equal(args[args.indexOf("--image")+1], ref);
    assert.ok(args.includes("forced_login_method=\"chatgpt\"") && args.includes("--ignore-user-config"));
    if (policy !== "existing") {
      await mkdir(sub);
      await writeFile(source, png);
    }
    return {code:0, stderr:"", stdout:[{type:"thread.started", thread_id:id},
      {type:"item.completed",item:{type:"agent_message",text:"/untrusted/file.png"}}, {type:"turn.completed"}].map(x=>JSON.stringify(x)).join("\n")};
  };
  const run = generateCodexImage(exec, {cwd:dir,prompt:"edit the reference",reference:ref});
  if (policy === "existing") {
    await assert.rejects(run, /Codex/);
  } else if (policy === "copy-error") {
    await assert.rejects(run, {code:"EEXIST"});
  } else {
    const result = await run;
    assert.equal(result.thread,id);
    assert.equal(result.path.startsWith(process.env.PI_STUDIO_IMAGE_DIR + "/"),true);
    assert.deepEqual(await readFile(result.path), png);
  }
  if (policy === "ephemeral") await assert.rejects(readFile(source), {code:"ENOENT"});
  else assert.deepEqual(await readFile(source), png);
  assert.deepEqual(await readFile(join(sibling, "keep.png")), png);
}

for (const policy of ["local", "ephemeral", "existing", "copy-error"]) {
  test(`only the PNG of this completed ChatGPT thread reaches the UI: ${policy}`, t => checkThreadPolicy(t, policy));
}

test("API-key login and expired subscription login do not fall back", async () => {
  let calls = 0;
  await assert.rejects(generateCodexImage(async () => {
    calls++; return {code:0,stdout:"Logged in using an API key",stderr:""};
  }, {cwd:tmpdir(),prompt:"test"}), /ChatGPT/);
  assert.equal(calls,1);
  await assert.rejects(generateCodexImage(async (_cmd,args) => {
    calls++;return args.includes("login") ? {code:0,stdout:"Logged in using ChatGPT",stderr:""} :
      {code:1,stdout:"",stderr:"401 Unauthorized"};
  }, {cwd:tmpdir(),prompt:"test"}), /codex login --device-auth/);
  assert.equal(calls,3);
});
