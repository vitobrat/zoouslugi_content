#!/usr/bin/env node
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { appendFile, mkdir, readFile, symlink, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { createInterface } from "node:readline";
import { setTimeout as delay } from "node:timers/promises";

const root = process.env.CODEX_HOME;
const config = JSON.parse(await readFile(join(root,"case.json")));
const threadId = config.thread ?? randomUUID(), turnId = randomUUID();
const folder = join(root,"generated_images",threadId);
const path = join(folder,"image.png");
const emit = value => process.stdout.write(JSON.stringify(value) + "\n");
const notify = (method, params) => emit({method,params:{threadId, ...params}});
const turn = status => ({id:turnId,status,error:null});

assert.deepEqual(process.argv.slice(2,5), ["app-server","--listen","stdio://"]);
assert.ok(process.argv.includes("forced_login_method=\"chatgpt\""));
assert.equal(process.env.OPENAI_API_KEY, undefined);
assert.equal(process.env.OPENAI_BASE_URL, undefined);
assert.equal(process.env.HOME, process.cwd());
for await (const line of createInterface({input:process.stdin})) {
  const {id,method,params} = JSON.parse(line);
  const reply = result => emit({id,result});
  if (method === "initialize") reply({userAgent:"fixture"});
  else if (method === "initialized") continue;
  else if (method === "account/read") reply({account:{type:config.auth ?? "chatgpt"}});
  else if (method === "thread/start") {
    assert.equal(params.ephemeral,true);
    assert.equal(params.sandbox,"read-only");
    assert.equal(params.approvalPolicy,"never");
    reply({thread:{id:threadId,ephemeral:true,modelProvider:"openai"}, modelProvider:"openai",
      cwd:process.cwd(), sandbox:{type:"readOnly",networkAccess:false},approvalPolicy:"never",
      instructionSources:[],model:"fixture"});
  } else {
    assert.equal(method,"turn/start");
    assert.equal(params.threadId,threadId);
    if (config.reference) assert.deepEqual(params.input[0],{type:"localImage",path:config.reference});
    const prompt = params.input.at(-1).text.split("\n").at(-1);
    const scenario = prompt.split(" ")[0];
    await appendFile(join(root,"turns"), prompt + "\n");
    reply({turn:turn("inProgress")});
    notify("turn/started",{turn:turn("inProgress")});
    if (scenario === "hang") {
      await delay(30000);
      break;
    }
    if (scenario === "broken") {
      process.stdout.write("{bad\n");
      break;
    }
    if (["auth","limit","busy"].includes(scenario)) {
      const code = {auth:"unauthorized",limit:"usageLimitExceeded",busy:"serverOverloaded"}[scenario];
      notify("error",{turnId, willRetry:false,error:{codexErrorInfo:code,message:"private data"}});
      continue;
    }
    const png = await readFile(join(root,`${prompt}.png`));
    const item = {id:"image",type:"imageGeneration",status:"in_progress",result:""};
    if (scenario !== "no-call") {
      notify("item/started",{turnId,item});
      if (scenario === "duplicate") notify("item/started",{turnId,item:{...item,id:"another"}});
      const saved = ["ok","late","multiple","symlink","different","file-only","slow-close","slow-mismatch"].includes(scenario);
      if (saved) {
        await mkdir(folder, {recursive:true});
        if (scenario === "symlink") await symlink(join(root,`${prompt}.png`),path);
        else if (scenario !== "late") await writeFile(path, ["different","slow-mismatch"].includes(scenario) ? png.subarray(0,20) : png);
        if (scenario === "multiple") await writeFile(join(folder,"extra.png"),png);
      }
      const inline = !["late","missing","failed","file-only"].includes(scenario);
      notify("item/completed",{
        turnId: scenario === "wrong-turn" ? randomUUID() : turnId,
        threadId: scenario === "wrong-thread" ? randomUUID() : threadId,
        item:{...item, id: scenario === "wrong-item" ? "another" : item.id,
          status:scenario === "failed" ? "failed" : "completed", revisedPrompt:"private data",
          savedPath:scenario === "foreign" ? join(root,"outside.png") : saved ? path : undefined,
          result:inline ? (scenario === "invalid" ? png.subarray(0,32) : png).toString("base64") : ""},
      });
    }
    if (scenario === "eof") {
      process.stdin.destroy();
      break;
    }
    notify("item/completed",{turnId,item:{type:"agentMessage",text:"private data: /untrusted/file.png"}});
    notify("turn/completed",{turn:turn(scenario === "interrupted" ? "interrupted" : "completed")});
    if (scenario.startsWith("slow-")) await delay(30000);
    if (scenario === "external") process.kill(process.pid, "SIGKILL");
    if (scenario === "bad-exit") process.exitCode = 1;
    if (scenario === "late") {
      await delay(100);
      await writeFile(path,png);
    }
  }
}
