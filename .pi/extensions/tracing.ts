/** Record public Pi events outside the author workspace. Never modify a request. */
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { createHash } from "node:crypto";
import { appendFileSync, mkdirSync, writeFileSync } from "node:fs";

const limit = 64 * 1024 * 1024;
const privateField = /^(?:authorization|headers?|cookie|set-cookie|password|secret|api[-_]?key|(?:access|refresh|id)[-_]?token|encrypted_content|thinking(?:Signature)?|signature|textSignature|prompt_cache_key)$/i;

function scrub(text: string) {
  return text.replace(/\b(?:Bearer\s+[\w.+/=-]+|sk-[\w-]{8,}|eyJ[\w-]+\.[\w-]+\.[\w-]+)/gi, "[redacted]")
    .replace(/((?:authorization|cookie|password|secret|api[-_]?key|(?:access|refresh|id)[-_]?token)["']?\s*[:=]\s*["']?)[^"'\s,;]+/gi, "$1[redacted]")
    .replace(/data:image\/[\w.+-]+;base64,[A-Za-z0-9+/=]+/gi, "[embedded image]");
}

export default function tracing(pi: ExtensionAPI) {
  const file = process.env.PI_STUDIO_TRACE_LOG;
  if (!file) return;
  let written = 0, mediaBytes = 0, stopped = false;
  const saved = new Set<string>();

  function image(data: string) {
    const bytes = Buffer.from(data, "base64");
    const sha256 = createHash("sha256").update(bytes).digest("hex");
    if (!saved.has(sha256) && mediaBytes + bytes.length <= limit) {
      mkdirSync(`${file}.media`, {recursive: true, mode: 0o700});
      writeFileSync(`${file}.media/${sha256}`, bytes, {flag: "wx", mode: 0o600});
      saved.add(sha256);
      mediaBytes += bytes.length;
    }
    return {sha256, size: bytes.length, saved: saved.has(sha256)};
  }

  function filter(key: string, value: any): unknown {
    if (privateField.test(key)) return undefined;
    if (typeof value === "string") {
      if (key === "image_url" && value.startsWith("data:image/")) return image(value.split(",")[1]);
      return scrub(value);
    }
    if (value?.type === "image" && typeof value.data === "string")
      return {type: "image", mimeType: value.mimeType, ...image(value.data)};
    if (["thinking", "redacted_thinking", "reasoning"].includes(value?.type)) return undefined;
    return value;
  }

  function record(event: string, fields: object) {
    if (stopped) return;
    try {
      const line = JSON.stringify({event, time: Date.now(), ...fields}, filter) + "\n";
      written += Buffer.byteLength(line);
      if (written > limit) {
        stopped = true;
        appendFileSync(file!, JSON.stringify({event: "truncated", time: Date.now()}) + "\n");
      } else {
        appendFileSync(file!, line, {mode: 0o600});
      }
    } catch {
      stopped = true;
      try { appendFileSync(file!, JSON.stringify({event: "capture_error", time: Date.now()}) + "\n"); }
      catch { /* A failed observer must not stop paid work. */ }
    }
  }

  pi.on("session_start", () => { record("connected", {}); });
  pi.on("before_agent_start", ({prompt}) => { record("prompt", {prompt}); });
  pi.on("before_provider_request", ({payload}) => {
    const {model, instructions, input, messages, tools, tool_choice, reasoning, text, temperature, max_output_tokens} =
      (payload ?? {}) as Record<string, any>;
    record("request", {model, instructions, input, messages, tools, tool_choice, effort: reasoning?.effort,
      text, temperature, max_output_tokens});
  });
  pi.on("after_provider_response", ({status}) => { record("http", {status}); });
  pi.on("message_end", ({message}) => {
    if (message.role !== "assistant") return;
    const {provider, model, content, stopReason, usage} = message;
    record("response", {provider, model, content: content.filter(b => b.type === "text" || b.type === "toolCall"),
      stopReason, usage: usage && {input: usage.input, output: usage.output, cacheRead: usage.cacheRead,
        cacheWrite: usage.cacheWrite, totalTokens: usage.totalTokens}});
  });
  pi.on("tool_execution_start", ({toolCallId, toolName, args}) => {
    record("tool_start", {id: toolCallId, tool: toolName, args});
  });
  const imageErrors = new Map<string, unknown>();
  pi.events?.on("studio:image-failure", (data) => {
    const {id, audit} = data as {id:string; audit:unknown};
    imageErrors.set(id, audit);
  });
  pi.on("tool_execution_end", ({toolCallId, toolName, result, isError}) => {
    record("tool_end", {id: toolCallId, tool: toolName, isError, content: result?.content,
      audit: toolName === "image_generate" ? imageErrors.get(toolCallId) ?? result?.details?.audit :
        toolName === "instagram_reference" ? result?.details?.audit : undefined});
    imageErrors.delete(toolCallId);
  });
}
