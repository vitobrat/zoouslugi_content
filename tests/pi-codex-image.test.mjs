import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { chmod, copyFile, mkdir, mkdtemp, readFile, readdir, rm, watch, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import sharp from "sharp";
import { generateCodexImage } from "../.pi/lib/codex-image.mjs";

async function setup(t, config = {}, ephemeral = true) {
  const dir = await mkdtemp(join(tmpdir(), "pi-threads-"));
  const work = join(dir,"work"), output = join(work,"images");
  await copyFile(new URL("fixtures/codex-app-server.mjs", import.meta.url),join(dir,"codex"));
  await chmod(join(dir,"codex"),0o700);
  await writeFile(join(dir,"case.json"),JSON.stringify(config));
  const env = {
    CODEX_HOME:dir, PATH:`${dir}:${process.env.PATH}`, PI_EPHEMERAL_CODEX_IMAGES:ephemeral ? "1" : "0",
    PI_STUDIO_WORK_DIR:work, PI_STUDIO_IMAGE_DIR:output, OPENAI_API_KEY:"ignored", OPENAI_BASE_URL:"ignored",
  };
  const original = {...process.env};
  Object.assign(process.env,env);
  t.after(async () => {
    for (const key of Object.keys(env)) {
      if (original[key] === undefined) delete process.env[key];
      else process.env[key] = original[key];
    }
    await rm(dir,{recursive:true,force:true});
  });
  return {dir,work,output};
}

for (const policy of ["local","ephemeral","existing","copy-error"]) {
  test(`only the PNG of this completed ChatGPT thread reaches the UI: ${policy}`, async t => {
    const config = {thread:randomUUID()};
    const {dir,work,output} = await setup(t,config,policy !== "local");
    const reference = join(dir,"ok.png");
    const png = await sharp({create:{width:8,height:8,channels:3,background:"blue"}}).png().toBuffer();
    await writeFile(reference,png);
    await writeFile(join(dir,"case.json"),JSON.stringify({...config,reference}));
    await mkdir(work);
    const folder = join(dir,"generated_images",config.thread);
    const source = join(folder,"image.png");
    const sibling = join(dir,"generated_images",randomUUID());
    await mkdir(sibling,{recursive:true});
    await writeFile(join(sibling,"keep.png"),png);
    if (policy === "existing") {
      await mkdir(folder);
      await writeFile(source,png);
    }
    if (policy === "copy-error") await writeFile(output,"occupied");
    const request = {cwd:work,prompt:"ok",reference};
    const run = generateCodexImage(request);
    if (policy === "existing") {
      await assert.rejects(run,{code:"IMAGE_OUTPUT_AMBIGUOUS"});
      await assert.rejects(readFile(join(dir,"turns")),{code:"ENOENT"});
    } else if (policy === "copy-error") {
      await assert.rejects(run,{code:"EEXIST"});
      // Rebuild the retry workspace from the private draft, without another Codex turn.
      const saved = JSON.parse(await readFile(join(dir,"images.jsonl"),"utf8"));
      await rm(output);
      await mkdir(output);
      await copyFile(join(dir,"generated",saved.name),join(output,saved.name));
      const retry = await generateCodexImage(request);
      assert.equal(retry.audit.status,"reused");
      assert.equal(retry.thread,config.thread);
      assert.deepEqual(await readFile(retry.path),png);
      assert.equal(await readFile(join(dir,"turns"),"utf8"),"ok\n");
    } else {
      const saved = await run;
      assert.equal(saved.thread,config.thread);
      assert.equal(saved.path.startsWith(output+"/"),true);
      assert.deepEqual(await readFile(saved.path),png);
      await writeFile(saved.path,"tampered");
      await assert.rejects(generateCodexImage(request),{code:"IMAGE_OUTPUT_INVALID"});
      assert.equal(await readFile(join(dir,"turns"),"utf8"),"ok\n");
    }
    if (policy === "ephemeral") await assert.rejects(readFile(source),{code:"ENOENT"});
    else assert.deepEqual(await readFile(source),png);
    assert.deepEqual(await readFile(join(sibling,"keep.png")),png);
  });
}

test("API-key login and external configuration are rejected before sending a prompt",async t => {
  const {dir} = await setup(t,{auth:"apiKey"});
  const run = () => generateCodexImage({cwd:dir,prompt:"test"});
  await assert.rejects(run,{code:"IMAGE_AUTH_FAILED"});
  await writeFile(join(dir,"config.toml"),"");
  await assert.rejects(run,{code:"IMAGE_SERVER_CONFIG"});
  await assert.rejects(readFile(join(dir,"turns")),{code:"ENOENT"});
});

test("cancellation stops a pending server without replay", {timeout:8000}, async t => {
  const {dir} = await setup(t);
  const controller = new AbortController();
  const events = watch(dir);
  const run = generateCodexImage({cwd:dir,prompt:"hang",signal:controller.signal});
  for await (const event of events) {
    if (event.filename === "turns") break;
  }
  controller.abort();
  await assert.rejects(run,{code:"IMAGE_CANCELLED"});
});

test("separate image, turn, transport, ownership and file errors", async t => {
  const {dir,work,output} = await setup(t);
  const codes = {
    invalid:"IMAGE_OUTPUT_INVALID", different:"IMAGE_OUTPUT_INVALID", symlink:"IMAGE_OUTPUT_INVALID",
    foreign:"IMAGE_OUTPUT_INVALID", multiple:"IMAGE_OUTPUT_AMBIGUOUS", duplicate:"IMAGE_OUTPUT_AMBIGUOUS",
    limit:"IMAGE_RATE_LIMIT", auth:"IMAGE_AUTH_FAILED", busy:"IMAGE_SERVER_BUSY",
    failed:"IMAGE_TOOL_FAILED", missing:"IMAGE_OUTPUT_MISSING", "no-call":"IMAGE_TOOL_NOT_CALLED",
    interrupted:"IMAGE_TURN_FAILED", eof:"IMAGE_SERVER_CLOSED", "bad-exit":"IMAGE_SERVER_CLOSED",
    external:"IMAGE_SERVER_CLOSED", "slow-mismatch":"IMAGE_OUTPUT_INVALID",
    broken:"IMAGE_SERVER_PROTOCOL",
    "wrong-turn":"IMAGE_SERVER_PROTOCOL", "wrong-thread":"IMAGE_SERVER_PROTOCOL", "wrong-item":"IMAGE_SERVER_PROTOCOL",
  };
  const png = await sharp({create:{width:8,height:8,channels:3,background:"red"}}).png().toBuffer();
  await Promise.all(Object.entries(codes).map(async ([prompt,code]) => {
    await writeFile(join(dir,`${prompt}.png`),png);
    const audit = {};
    await assert.rejects(generateCodexImage({cwd:work,prompt,audit}),{code});
    assert.equal(audit.code,code);
    assert.ok(!JSON.stringify(audit).includes("private data"));
    if (prompt === "failed") assert.ok(audit.completed && audit.tool === "failed");
  }));
  await assert.rejects(readdir(output),{code:"ENOENT"});
  assert.deepEqual((await readFile(join(dir,"turns"),"utf8")).trim().split("\n").sort(),Object.keys(codes).sort());
});

test("our shutdown timeout preserves the completed image and its reuse receipt", {timeout:8000}, async t => {
  const {dir,work} = await setup(t);
  const png = await sharp({create:{width:48,height:60,channels:3,background:"green"}}).png().toBuffer();
  await writeFile(join(dir,"slow-close.png"),png);
  const request = {cwd:work,prompt:"slow-close"};
  const {audit,path} = await generateCodexImage(request);
  assert.ok(audit.completed && audit.forcedShutdown);
  assert.equal(audit.exitSignal,"SIGKILL");
  assert.equal(audit.exit,null);
  assert.equal(audit.source,"result+file");
  assert.deepEqual(await readFile(path),png);
  assert.equal((await generateCodexImage(request)).path,path);
  assert.equal(await readFile(join(dir,"turns"),"utf8"),"slow-close\n");
});

test("20 concurrent calls keep exact PNGs and reuse them without another turn",async t => {
  const {dir,work} = await setup(t);
  const scenarios = ["inline","late","file-only",...Array(17).fill("ok")];
  const results = await Promise.all(scenarios.map(async (scenario,n) => {
    const png = await sharp({create:{width:8,height:8,channels:3,background:{r:n,g:30,b:70}}}).png().toBuffer();
    const prompt = `${scenario} ${n}`;
    await writeFile(join(dir,`${prompt}.png`),png);
    const request = {cwd:work,prompt};
    const saved = await generateCodexImage(request);
    assert.deepEqual(await readFile(saved.path),png);
    assert.equal(saved.audit.source,scenario === "inline" ? "result" : scenario === "ok" ? "result+file" : "file");
    assert.equal(saved.audit.transport,"app-server");
    assert.equal(saved.audit.tool,"completed");
    assert.ok(saved.audit.completed);
    const reused = await generateCodexImage(request);
    assert.equal(reused.path,saved.path);
    assert.equal(reused.audit.status,"reused");
    return saved.thread;
  }));
  assert.equal(new Set(results).size,20);
  assert.equal((await readFile(join(dir,"turns"),"utf8")).trim().split("\n").length,20);
});
