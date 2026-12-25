import { createHash, randomUUID } from "node:crypto";
import { setTimeout as delay } from "node:timers/promises";
import { createRequire } from "node:module";
import { constants } from "node:fs";
import { appendFile, lstat, mkdir, mkdtemp, open, readFile, readdir, realpath, rm, unlink, writeFile } from "node:fs/promises";
import { homedir, tmpdir } from "node:os";
import { basename, dirname, join, resolve } from "node:path";
import { fault, requestImage } from "./codex-app-server.mjs";

const hash = data => createHash("sha256").update(data).digest("hex");
const maxBytes = 128 * 1024 ** 2;

async function validate(bytes) {
  const sharp = createRequire(import.meta.url)("sharp");
  if (bytes.length > maxBytes || !bytes.subarray(0,8).equals(Buffer.from("89504e470d0a1a0a","hex")))
    throw fault("IMAGE_OUTPUT_INVALID");
  try {
    await sharp(bytes, {failOn:"warning", limitInputPixels:32000000}).resize(1,1).raw().toBuffer();
  } catch { throw fault("IMAGE_OUTPUT_INVALID"); }
  return bytes;
}

async function collect(thread, signal, audit, item) {
  const expected = join(thread, item.id.replace(/[^\w-]/g, "_") + ".png");
  if (item.savedPath != null && item.savedPath !== expected) throw fault("IMAGE_OUTPUT_INVALID");
  let inline;
  if (item.result) {
    if (typeof item.result !== "string" || item.result.length > Math.ceil(maxBytes / 3) * 4)
      throw fault("IMAGE_OUTPUT_INVALID");
    const bytes = Buffer.from(item.result, "base64");
    if (bytes.toString("base64") !== item.result) throw fault("IMAGE_OUTPUT_INVALID");
    inline = await validate(bytes);
    audit.source = "result";
  }
  if (!inline && !item.savedPath) throw fault("IMAGE_OUTPUT_MISSING");
  let code = "IMAGE_OUTPUT_MISSING";
  for (const ms of inline ? [0] : [0, 100, 250, 500, 1000, 1500]) {
    if (ms) await delay(ms, undefined, {signal});
    try {
      if (await realpath(thread) !== thread) throw fault("IMAGE_OUTPUT_INVALID");
      audit.directory = true;
      const files = (await readdir(thread, {withFileTypes:true})).filter(f => f.name.endsWith(".png"));
      audit.pngs = files.length;
      if (files.length > 1) throw fault("IMAGE_OUTPUT_AMBIGUOUS");
      if (!files.length) continue;
      if (!files[0].isFile() || join(thread, files[0].name) !== expected) throw fault("IMAGE_OUTPUT_INVALID");
      const source = join(thread, files[0].name);
      const handle = await open(source, constants.O_RDONLY | constants.O_NOFOLLOW);
      try {
        const original = await handle.stat();
        code = "IMAGE_OUTPUT_INVALID";
        if (!original.isFile() || original.nlink !== 1 || original.size > maxBytes) throw fault(code);
        const bytes = await handle.readFile();
        if (inline && !inline.equals(bytes)) throw fault(code);
        if (bytes.length !== original.size) continue;
        if (!inline) {
          try { await validate(bytes); }
          catch (error) {
            if (error.code !== code) throw error;
            continue;
          }
        }
        audit.source = inline ? "result+file" : "file";
        return {source, original, bytes:inline ?? bytes};
      } finally { await handle.close(); }
    } catch (error) {
      if (error.code !== "ENOENT") throw error;
    }
  }
  if (inline) return {bytes:inline};
  throw fault(code);
}

export async function generateCodexImage({ cwd, prompt, reference, signal, audit = {} }) {
  const started = Date.now();
  const home = homedir();
  const codexHome = resolve(process.env.CODEX_HOME || join(home, ".codex"));
  const dir = await mkdtemp(join(tmpdir(), "pi-codex-image-"));
  try {
    const ref = reference ? await realpath(reference.startsWith("~/") ? join(home, reference.slice(2)) :
      resolve(cwd, reference)) : null;
    if (ref && !(await lstat(ref)).isFile()) throw new Error("Референс должен быть файлом.");
    const output = resolve(process.env.PI_STUDIO_IMAGE_DIR || join(cwd, "data/pi-manual"));
    const work = process.env.PI_STUDIO_WORK_DIR;
    const journal = work && output === join(work, "images") ? join(dirname(work), "images.jsonl") : null;
    const preserved = journal && join(dirname(journal), "generated");
    const request = hash(JSON.stringify([prompt, ref && hash(await readFile(ref))]));
    if (journal) {
      const saved = await readFile(journal, "utf8").catch(e => { if (e.code !== "ENOENT") throw e; return ""; });
      for (const line of saved.split("\n").filter(Boolean)) {
        const entry = JSON.parse(line);
        if (entry.request !== request || !/^pi-image-[a-f0-9-]{36}\.png$/.test(entry.name)) continue;
        const path = join(output, entry.name);
        const info = await lstat(path).catch(e => { if (e.code !== "ENOENT") throw e; });
        if (!info || !info.isFile() || info.nlink !== 1 || info.size > maxBytes ||
            await realpath(path) !== path || hash(await readFile(path)) !== entry.digest)
          throw fault("IMAGE_OUTPUT_INVALID");
        Object.assign(audit, {status:"reused", thread:entry.thread});
        return {path, thread:entry.thread, audit};
      }
    }
    const images = join(codexHome, "generated_images");
    const item = await requestImage({
      dir, codexHome, prompt, reference:ref, signal, audit,
      async beforeTurn(id) {
        await mkdir(images, {recursive:true, mode:0o700});
        if (await realpath(images) !== images) throw fault("IMAGE_OUTPUT_INVALID");
        if ((await readdir(images)).includes(id)) throw fault("IMAGE_OUTPUT_AMBIGUOUS");
      },
    });
    const id = audit.thread;
    const thread = join(images, id);
    Object.assign(audit, {directory:false, pngs:0});
    const {source, original, bytes} = await collect(thread, signal, audit, item);
    audit.bytes = bytes.length;
    if (signal?.aborted) throw fault("IMAGE_CANCELLED");
    const path = join(output, `pi-image-${randomUUID()}.png`);
    // Keep the verified image recoverable even if the workspace copy fails.
    if (journal) {
      await mkdir(preserved, {recursive:true, mode:0o700});
      await writeFile(join(preserved,basename(path)), bytes, {flag:"wx",mode:0o600});
      await appendFile(journal, JSON.stringify({
        request, name:basename(path), thread:id, digest:hash(bytes),
      }) + "\n", {mode:0o600});
    }
    await mkdir(output, { recursive: true });
    if (await realpath(output) !== output) throw new Error("Недопустимый каталог изображений.");
    await writeFile(path, bytes, {flag:"wx",mode:0o600});
    if (source && process.env.PI_EPHEMERAL_CODEX_IMAGES === "1") {
      const current = await lstat(source);
      const copy = await lstat(path);
      if (await realpath(thread) === thread && current.isFile() && current.nlink === 1 &&
          current.dev === original.dev && current.ino === original.ino && current.ctimeMs === original.ctimeMs &&
          copy.isFile() && copy.size === original.size && (copy.dev !== current.dev || copy.ino !== current.ino)) {
        await unlink(source);
      }
    }
    audit.status = "saved";
    return { path, thread:id, audit };
  } catch (error) {
    audit.status = "failed";
    audit.code = signal?.aborted ? "IMAGE_CANCELLED" :
      error.code?.startsWith("IMAGE_") ? error.code : "IMAGE_IO_ERROR";
    if (signal?.aborted) throw fault("IMAGE_CANCELLED");
    throw error;
  } finally {
    audit.elapsedMs = Date.now() - started;
    await rm(dir, { recursive: true, force: true });
  }
}
