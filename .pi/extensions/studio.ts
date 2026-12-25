import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { generateCodexImage } from "../lib/codex-image.mjs";

/** Accept a canonical HTTP date, not arbitrary strings recognized by Date.parse. */
function httpDate(value?: string): number | undefined {
  if (!value || value.length !== 29) return;
  const date = new Date(value);
  return date.toUTCString() === value ? date.getTime() : undefined;
}

/** Report seconds relative to the provider clock when available. */
function retrySeconds(value?: string, date?: string): number | undefined {
  if (value && /^\d{1,6}$/.test(value)) return Number(value);
  const until = httpDate(value);
  if (until === undefined) return;
  const delay = Math.ceil((until - (httpDate(date) ?? Date.now())) / 1000);
  return delay > 0 && delay <= 604800 ? delay : undefined;
}

export default function studio(pi: ExtensionAPI) {
  // Capture facts that Pi can drop when normalizing HTTP and stream errors.
  const ready = process.env.PI_STUDIO_FENCE_READY;
  if (ready) {
    let codes = {};
    try {
      codes = JSON.parse(readFileSync(join(process.env.PI_STUDIO_PROJECT!, "pi_runtime/provider_codes.json"), "utf8"));
    } catch { /* RPC error handling remains available. */ }
    let request = 0;
    let status: number | undefined, retry: number | undefined, code: string | undefined;
    pi.on("before_provider_request", () => {
      request++;
      status = retry = code = undefined;
    });
    pi.on("after_provider_response", ({status: value, headers}) => {
      status = value >= 400 && value <= 599 ? value : undefined;
      code = undefined;
      const delay = headers?.["retry-after"] ?? headers?.["Retry-After"];
      retry = retrySeconds(delay, headers?.date ?? headers?.Date);
    });
    pi.on("provider_stream_event", ({data}) => {
      const event = data as {type?:string; code?:string; error?:{code?:string}; response?:{error?:{code?:string}}};
      if (event?.type !== "error" && event?.type !== "response.failed") return;
      const value = event.code ?? event.error?.code ?? event.response?.error?.code;
      code = typeof value === "string" && Object.hasOwn(codes, value) ? value : undefined;
    });
    pi.on("message_end", ({message}) => {
      if (message.role !== "assistant" || !["error", "length", "aborted"].includes(message.stopReason)) return;
      try {
        writeFileSync(`${ready}.provider`, JSON.stringify({request, status, retry, code}), {mode:0o600});
      } catch { /* Diagnostics must not interrupt a request. */ }
    });
  }
  let imageFailed = false;
  pi.registerTool({
    name: "image_generate",
    executionMode: "sequential",
    label: "OpenAI image · Codex subscription",
    description: "Generate or edit one image on request with OpenAI gpt-image-2 through the existing Codex ChatGPT login. Optional local image reference. Returns a new PNG; never falls back to API billing. Report failures without retrying.",
    parameters: Type.Object({
      prompt: Type.String({ minLength: 1, maxLength: 12000 }),
      reference: Type.Optional(Type.String()),
    }),
    async execute(_id, { prompt, reference }, signal, _update, ctx) {
      const work = process.env.PI_STUDIO_WORK_DIR;
      if (work && existsSync(join(dirname(work), "repair-only")))
        throw new Error("IMAGE_REPAIR_BLOCKED: при исправлении используй сохранённые иллюстрации.");
      if (imageFailed && ctx.mode !== "tui") throw new Error("Повторная генерация после ошибки не отправлена.");
      const audit: Record<string, unknown> = {};
      try {
        const details = await generateCodexImage({cwd:ctx.cwd, prompt, reference, signal, audit});
        return { content: [{ type: "text", text: details.path }], details };
      } catch (error) {
        imageFailed = true;
        pi.events.emit("studio:image-failure", {id:_id, audit});
        if (error instanceof Error && error.message.startsWith("IMAGE_")) throw error;
        throw new Error("IMAGE_IO_ERROR: не удалось получить файл иллюстрации.");
      }
    },
  });
}
