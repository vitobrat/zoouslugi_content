import { randomUUID } from "node:crypto";
import { constants } from "node:fs";
import { copyFile, lstat, mkdir, mkdtemp, open, readdir, realpath, rm, unlink } from "node:fs/promises";
import { homedir, tmpdir } from "node:os";
import { join, resolve } from "node:path";

const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

const loginHelp = "Нужен вход Codex через ChatGPT: codex login --device-auth. На сервере: docker compose run --rm --no-deps worker codex login --device-auth.";

function failure(message) {
  if (/quota|limit reached|usage limit|rate.limit|too many requests|\b429\b/i.test(message))
    return new Error("Достигнут лимит Codex. Повторите запрос позже.");
  if (/unauthori[sz]ed|not logged in|authentication|token could not be refreshed|\b401\b/i.test(message))
    return new Error(loginHelp);
  return new Error("Codex не завершил встроенную генерацию изображения. Повторной отправки не было.");
}

export async function generateCodexImage(exec, { cwd, prompt, reference, signal }) {
  const home = homedir();
  const codexHome = resolve(process.env.CODEX_HOME || join(home, ".codex"));
  const dir = await mkdtemp(join(tmpdir(), "pi-codex-image-"));
  // Only the official CLI reads the existing ChatGPT login. No API credentials or endpoint overrides.
  const args = ["-i", `HOME=${home}`, `PATH=${process.env.PATH}`, `CODEX_HOME=${codexHome}`, "LANG=C.UTF-8", "codex"];
  try {
    const ref = reference ? await realpath(resolve(cwd, reference)) : null;
    if (ref && !(await lstat(ref)).isFile()) throw new Error("Референс должен быть файлом.");
    const auth = await exec("/usr/bin/env", [...args, "login", "status"], { cwd: dir, signal, timeout: 10000 });
    if (auth.code !== 0 || !/^Logged in using ChatGPT\s*$/m.test(`${auth.stdout}\n${auth.stderr}`))
      throw new Error(loginHelp);
    const cmd = [...args, "-a", "never", "exec", "--ephemeral", "--skip-git-repo-check",
      "--ignore-user-config", "--ignore-rules", "--sandbox", "read-only", "--json",
      "-c", "forced_login_method=\"chatgpt\"", "-c", "model_provider=\"openai\"",
      "-c", "web_search=\"disabled\"", "--enable", "image_generation",
      "--disable", "shell_tool", "--disable", "multi_agent", "--disable", "plugins", "--disable", "apps",
      "--disable", "hooks"];
    if (ref) cmd.push("--image", ref);
    cmd.push("--", "Use the built-in OpenAI image generation tool exactly once to create one image. " +
      "Use the attached image as the reference if supplied. No shell, API key, fallback or retries. " +
      "Let Codex save its own image; do not copy it. If generation fails, report the reason.\n" + prompt);
    const images = join(codexHome, "generated_images");
    const ephemeral = process.env.PI_EPHEMERAL_CODEX_IMAGES === "1";
    const existing = ephemeral ? new Set(await readdir(images).catch(error => {
      if (error.code === "ENOENT") return [];
      throw error;
    })) : null;
    const result = await exec("/usr/bin/env", cmd, { cwd: dir, signal, timeout: 360000 });
    const events = result.stdout.trim().split("\n").filter(Boolean).map(line => {
      try { return JSON.parse(line); } catch { return {}; }
    });
    const threads = events.filter(e => e.type === "thread.started");
    const diagnostic = [result.stderr, ...events.map(e => e.error?.message || e.message || e.item?.text || "")].join("\n");
    if (result.code !== 0 || !events.some(e => e.type === "turn.completed") ||
        events.some(e => e.type === "turn.failed") || threads.length !== 1 || !uuid.test(threads[0].thread_id))
      throw failure(diagnostic);
    // The CLI stores built-in tool output by thread ID. Never trust paths in model text.
    const id = threads[0].thread_id;
    const thread = join(images, id);
    if (existing && (existing.has(id) || await realpath(thread) !== thread)) throw failure(diagnostic);
    const files = await readdir(thread, { withFileTypes: true }).catch(() => []);
    const pngs = files.filter(f => f.isFile() && f.name.endsWith(".png"));
    if (pngs.length !== 1) throw failure(diagnostic);
    const source = join(thread, pngs[0].name);
    const handle = await open(source, constants.O_RDONLY | constants.O_NOFOLLOW);
    const original = await handle.stat();
    try {
      const signature = Buffer.alloc(8);
      await handle.read(signature, 0, signature.length, 0);
      if (!signature.equals(Buffer.from("89504e470d0a1a0a", "hex"))) throw failure("");
    } finally { await handle.close(); }
    const output = resolve(process.env.PI_STUDIO_IMAGE_DIR || join(cwd, "data/pi-manual"));
    await mkdir(output, { recursive: true });
    if (await realpath(output) !== output) throw new Error("Недопустимый каталог изображений.");
    const path = join(output, `pi-image-${randomUUID()}.png`);
    await copyFile(source, path, constants.COPYFILE_EXCL);
    if (existing) {
      const current = await lstat(source);
      const copy = await lstat(path);
      if (await realpath(thread) === thread && current.isFile() && current.nlink === 1 &&
          current.dev === original.dev && current.ino === original.ino && current.ctimeMs === original.ctimeMs &&
          copy.isFile() && copy.size === original.size && (copy.dev !== current.dev || copy.ino !== current.ino)) {
        await unlink(source);
      }
    }
    return { path, thread: threads[0].thread_id };
  } finally { await rm(dir, { recursive: true, force: true }); }
}
