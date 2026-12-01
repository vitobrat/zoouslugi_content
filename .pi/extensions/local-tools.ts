import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { lstat, realpath } from "node:fs/promises";
import { homedir } from "node:os";
import { dirname, join, resolve, sep } from "node:path";

function within(path: string, dir: string) { return path === dir || path.startsWith(dir + sep); }

async function allowed(raw: string, root: string, tool: string) {
  const home = homedir();
  const work = process.env.PI_STUDIO_IMAGE_DIR ? dirname(process.env.PI_STUDIO_IMAGE_DIR) : join(root, "data/pi-manual");
  if (raw.startsWith("@") || /[\u00a0\u2000-\u200b\u202f\u205f\u3000]/u.test(raw)) return false;
  const path = resolve(root, raw.startsWith("~/") ? join(home, raw.slice(2)) : raw);
  const write = tool === "write" || tool === "edit";
  const readable = ["brand_assets","content_skills","pi_runtime","renderer",
    "package.json","../zoouslugi_ai_rules"].map(p => resolve(root,p)).concat([join(home,".agents/skills")]);
  if (!within(path, work) && (write || !readable.some(p => within(path,p)))) return false;
  // Reject symlink components, including dangling links in new output paths.
  for (let p = path;; p = dirname(p)) {
    try {
      const st = await lstat(p);
      if (st.isSymbolicLink() || (write && st.isFile() && st.nlink > 1)) return false;
      if (await realpath(p) !== p) return false;
      break;
    } catch (e) { if ((e as NodeJS.ErrnoException).code !== "ENOENT" || p === dirname(p)) return false; }
  }
  return true;
}

export default function localTools(pi: ExtensionAPI) {
  pi.on("tool_call", async (event, ctx) => {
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
}
