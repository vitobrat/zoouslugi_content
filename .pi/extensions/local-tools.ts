import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { writeFileSync } from "node:fs";
import { lstat, realpath } from "node:fs/promises";
import { homedir } from "node:os";
import { dirname, join, resolve, sep } from "node:path";

function within(path: string, dir: string) { return path === dir || path.startsWith(dir + sep); }

async function allowed(raw: string, root: string, tool: string) {
  const home = homedir();
  const work = process.env.PI_STUDIO_WORK_DIR ?? (process.env.PI_STUDIO_IMAGE_DIR ? dirname(process.env.PI_STUDIO_IMAGE_DIR) : join(root, "data/pi-manual"));
  if (raw.startsWith("@") || raw.startsWith("file:") || /[\u00a0\u2000-\u200b\u202f\u205f\u3000]/u.test(raw)) return false;
  let path = resolve(root, raw.startsWith("~/") ? join(home, raw.slice(2)) : raw);
  const write = tool === "write" || tool === "edit";
  const project = process.env.PI_STUDIO_PROJECT ?? root;
  const resources = ["brand_assets","content_skills","pi_runtime","renderer","package.json","../zoouslugi_ai_rules"];
  const readable = resources.map(p => resolve(project,p)).concat([join(home,".agents/skills")]);
  // Only the host creates these private-cwd aliases. Verify every descendant below the real root.
  if (root !== project) {
    for (const resource of resources) {
      const alias = resolve(root,resource);
      if (within(path,alias)) {
        path = resolve(project,resource) + path.slice(alias.length);
        break;
      }
    }
  }
  if (!within(path, work) && (write || !readable.some(p => within(path,p)))) return false;
  // Reject symlink components, including dangling links in new output paths.
  for (let p = path;; p = dirname(p)) {
    try {
      const st = await lstat(p);
      if (st.isSymbolicLink() || (within(path, work) && !st.isFile() && !st.isDirectory()) ||
          (st.isFile() && st.nlink > 1 && (write || within(path, work)))) return false;
      if (await realpath(p) !== p) return false;
      break;
    } catch (e) { if (!write || (e as NodeJS.ErrnoException).code !== "ENOENT" || p === dirname(p)) return false; }
  }
  return true;
}

export default function localTools(pi: ExtensionAPI) {
  pi.on("tool_call", async (event, ctx) => {
    if (process.env.PI_STUDIO_IDEAS_ONLY && !["read","ls","websearch","webfetch"].includes(event.toolName))
      return {block:true,reason:"На этапе идеи доступны только чтение и исследование."};
    if (process.env.PI_STUDIO_WORK_DIR && !["read","write","edit","ls","bash","websearch","webfetch","image_generate"].includes(event.toolName))
      return {block:true,reason:"Инструмент недоступен для этой работы."};
    if (["read","write","edit","find","grep","ls"].includes(event.toolName)) {
      const raw = (event.input as {path?:string}).path ?? ".";
      if (!(await allowed(raw,ctx.cwd,event.toolName))) return {block:true,reason:"Используйте папку текущей работы или материалы студии."};
    }
    if (event.toolName === "image_generate") {
      const ref = (event.input as {reference?: string}).reference;
      if (ref && !(await allowed(ref,ctx.cwd,"read"))) return {block:true,reason:"Недоступный путь к референсу."};
    }
  });
  pi.registerTool({
    name: "bash", label: "Local content shell",
    // Bash can change directory entries. Check sibling tools only after it exits.
    executionMode: "sequential",
    description: "Run a local WSL content/render command. Work from the studio root, write to $PI_WORK_DIR. No network, other agents, user credentials or external services; use websearch/webfetch for public pages.",
    parameters: Type.Object({ command: Type.String({minLength:1}), timeout: Type.Optional(Type.Number({minimum:1,maximum:600})) }),
    async execute(_id, {command,timeout}, signal, _update, ctx) {
      const result = await pi.exec(join(ctx.cwd,".venv/bin/python"), ["-I",join(ctx.cwd,"pi_runtime/local_shell.py"),command],
        { cwd:ctx.cwd,signal,timeout:(timeout || 120)*1000,maxBuffer:4*1024*1024 });
      const text = (result.stdout + result.stderr).slice(-64000);
      if (result.code !== 0) throw new Error(text || `Команда завершилась с кодом ${result.code}`);
      return {content:[{type:"text",text:text || "(no output)"}],details:{}};
    },
  });
  if (process.env.PI_STUDIO_FENCE_READY) pi.on("session_start", () => {
    const retry = pi.getSettings().retry;
    const expected = process.env.PI_STUDIO_IDEAS_ONLY ? ["read","ls","websearch","webfetch"] :
      ["read","write","edit","ls","bash","websearch","webfetch","image_generate"];
    if (retry?.enabled !== false || retry?.provider?.maxRetries !== 0 ||
        pi.getActiveTools().sort().join(",") !== expected.sort().join(",")) return;
    writeFileSync(process.env.PI_STUDIO_FENCE_READY!, "ready", {flag:"wx",mode:0o600});
  });
}
