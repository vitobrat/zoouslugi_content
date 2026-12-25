import { spawn } from "node:child_process";
import { lstat } from "node:fs/promises";
import { join } from "node:path";

const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
const maxFrame = 180 * 1024 ** 2; // One 128 MiB PNG as base64, plus the JSON envelope.
const errors = {
  IMAGE_AUTH_FAILED: "Нужен вход Codex через ChatGPT: codex login --device-auth.",
  IMAGE_RATE_LIMIT: "Достигнут лимит Codex. Повторите запрос позже.",
  IMAGE_SERVER_BUSY: "Сервис Codex перегружен.",
  IMAGE_SERVER_CONFIG: "Для Codex нужен изолированный профиль студии.",
  IMAGE_SERVER_PROTOCOL: "Не подтверждён ответ Codex App Server.",
  IMAGE_SERVER_CLOSED: "Связь с Codex App Server прервалась.",
  IMAGE_SERVER_TIMEOUT: "Истекло время ожидания Codex App Server.",
  IMAGE_CANCELLED: "Запрос иллюстрации прерван.",
  IMAGE_TURN_FAILED: "Codex не завершил ход.",
  IMAGE_TOOL_NOT_CALLED: "Ход завершён без события генерации изображения.",
  IMAGE_TOOL_FAILED: "Встроенная генерация Codex завершилась ошибкой.",
  IMAGE_OUTPUT_MISSING: "Codex не передал PNG.",
  IMAGE_OUTPUT_INVALID: "Codex вернул недопустимый PNG.",
  IMAGE_OUTPUT_AMBIGUOUS: "Не найден единственный новый PNG диалога Codex.",
};

export function fault(code) {
  return Object.assign(new Error(`${code}: ${errors[code]}`), {code});
}

function requireProtocol(ok) {
  if (!ok) throw fault("IMAGE_SERVER_PROTOCOL");
}

function serverError(error, fallback) {
  const info = error?.codexErrorInfo ?? error?.data?.codexErrorInfo;
  const status = typeof info === "object" && info ? Object.values(info)[0]?.httpStatusCode : error?.code;
  if (info === "usageLimitExceeded" || status === 429) return fault("IMAGE_RATE_LIMIT");
  if (info === "unauthorized" || status === 401) return fault("IMAGE_AUTH_FAILED");
  if (info === "serverOverloaded" || status === 503) return fault("IMAGE_SERVER_BUSY");
  return fault(fallback);
}

// A model's final explanation is a hint, never a provider status or a file path.
function messageHint(text) {
  if (/rate.?limit|quota|usage limit|too many requests|\b429\b/i.test(text)) return "limit";
  if (/unauthori[sz]ed|not logged in|authentication|\b401\b/i.test(text)) return "auth";
  if (/content policy|safety system|policy violation/i.test(text)) return "policy";
  if (/overload|service unavailable|\b503\b/i.test(text)) return "busy";
}

async function* records(stream) {
  let parts = [], size = 0;
  const decoder = new TextDecoder("utf-8", {fatal:true});
  // Returning on turn/completed must not break the server's stdout during shutdown.
  for await (const chunk of stream.iterator({destroyOnReturn:false})) {
    let start = 0;
    while (start < chunk.length) {
      const end = chunk.indexOf(10, start);
      const part = chunk.subarray(start, end === -1 ? chunk.length : end);
      size += part.length;
      requireProtocol(size <= maxFrame);
      parts.push(part);
      if (end === -1) break;
      let value;
      try {
        value = JSON.parse(decoder.decode(Buffer.concat(parts, size)));
      } catch {
        throw fault("IMAGE_SERVER_PROTOCOL");
      }
      parts = [];
      size = 0;
      requireProtocol(value && typeof value === "object" && !Array.isArray(value));
      yield value;
      start = end + 1;
    }
  }
  if (size) throw fault("IMAGE_SERVER_PROTOCOL");
}

async function exchange(child, {dir, prompt, reference, audit, beforeTurn}) {
  let pending;
  const send = (method, params) => {
    pending = method;
    child.stdin.write(JSON.stringify({id:method, method, params}) + "\n");
  };
  const started = Date.now();
  let image, imageId, turnStarted = false, hint;
  send("initialize", {clientInfo:{name:"pi_content_studio", version:"1"}});
  for await (const event of records(child.stdout)) {
    if ("id" in event) {
      // No server-initiated approvals, credential requests or dynamic tools.
      requireProtocol(!event.method && pending && event.id === pending);
      if (event.error) throw serverError(event.error, "IMAGE_SERVER_PROTOCOL");
      const result = event.result;
      requireProtocol(result && typeof result === "object");
      if (pending === "initialize") {
        requireProtocol(typeof result.userAgent === "string");
        child.stdin.write(JSON.stringify({method:"initialized", params:{}}) + "\n");
        send("account/read", {refreshToken:false});
      } else if (pending === "account/read") {
        if (result.account?.type !== "chatgpt") throw fault("IMAGE_AUTH_FAILED");
        audit.loginMs = Date.now() - started;
        send("thread/start", {
          cwd:dir, ephemeral:true, modelProvider:"openai", approvalPolicy:"never", sandbox:"read-only",
        });
      } else if (pending === "thread/start") {
        const thread = result.thread;
        requireProtocol(typeof thread?.id === "string" && uuid.test(thread.id) &&
          thread.ephemeral === true && thread.modelProvider === "openai" &&
          result.modelProvider === "openai" && result.approvalPolicy === "never" && result.cwd === dir &&
          result.sandbox?.type === "readOnly" && result.sandbox.networkAccess === false &&
          result.instructionSources?.length === 0);
        audit.thread = thread.id;
        if (typeof result.model === "string" && /^[\w.-]{1,100}$/.test(result.model)) audit.model = result.model;
        await beforeTurn(thread.id);
        const input = [{type:"text", text_elements:[], text:
          "Use the built-in image_gen.imagegen tool exactly once to create one image. " +
          (reference ? "Edit the attached image using num_last_images_to_include=1. " : "") +
          "No shell, API key, fallback or retries. Do not copy the image. Report any failure.\n" + prompt}];
        if (reference) input.unshift({type:"localImage", path:reference});
        send("turn/start", {threadId:thread.id, input});
      } else {
        requireProtocol(pending === "turn/start" && typeof result.turn?.id === "string" &&
          uuid.test(result.turn.id) && result.turn.status === "inProgress");
        audit.turn = result.turn.id;
        pending = null;
      }
      continue;
    }
    const {method, params} = event;
    requireProtocol(typeof method === "string");
    if (!["turn/started","item/started","item/completed","error","turn/completed"].includes(method)) continue;
    requireProtocol(!pending && params?.threadId === audit.thread &&
      (method.startsWith("turn/") ? params.turn?.id : params.turnId) === audit.turn);
    if (method === "turn/started") {
      requireProtocol(!turnStarted && params.turn.status === "inProgress");
      turnStarted = true;
    } else if (method === "error") {
      if (!params.willRetry) throw serverError(params.error, "IMAGE_TURN_FAILED");
      audit.reconnects = (audit.reconnects ?? 0) + 1;
    } else if (method === "turn/completed") {
      const {turn} = params;
      requireProtocol(turnStarted);
      audit.completed = turn.status === "completed" && !turn.error;
      if (!audit.completed) throw serverError(turn.error, "IMAGE_TURN_FAILED");
      if (!image && hint) audit.messageHint = hint;
      if (!imageId) throw fault("IMAGE_TOOL_NOT_CALLED");
      if (audit.tool === "failed") throw fault("IMAGE_TOOL_FAILED");
      requireProtocol(image);
      return image;
    } else {
      requireProtocol(turnStarted && typeof params.item?.type === "string");
      const item = params.item;
      if (item.type === "agentMessage" && method === "item/completed") {
        hint = messageHint(item.text);
      }
      if (item.type !== "imageGeneration") continue;
      if (method === "item/started") {
        if (imageId) throw fault("IMAGE_OUTPUT_AMBIGUOUS");
        requireProtocol(typeof item.id === "string" && /^[\w.-]{1,200}$/.test(item.id) && item.status === "in_progress");
        imageId = item.id;
        audit.tool = "started";
      } else {
        requireProtocol(imageId && item.id === imageId && audit.tool === "started" &&
          ["completed", "failed"].includes(item.status));
        audit.tool = item.status;
        audit.hasResult = Boolean(item.result);
        audit.hasSavedPath = Boolean(item.savedPath);
        if (item.status === "completed") image = {id:imageId, result:item.result, savedPath:item.savedPath};
      }
    }
  }
  throw fault("IMAGE_SERVER_CLOSED");
}

/** Run one ephemeral thread on private stdio. Never replay a submitted turn. */
export async function requestImage(options) {
  const {dir, codexHome, signal, audit} = options;
  if (signal?.aborted) throw fault("IMAGE_CANCELLED");
  // Unlike exec, app-server has no --ignore-user-config. Use the dedicated login volume only.
  for (const name of ["config.toml","rules","AGENTS.md","AGENTS.override.md","hooks.json"]) {
    const entry = await lstat(join(codexHome, name)).catch(e => {
      if (e.code !== "ENOENT") throw e;
    });
    if (entry) throw fault("IMAGE_SERVER_CONFIG");
  }
  const started = Date.now();
  Object.assign(audit, {transport:"app-server", completed:false, tool:"unobserved", forcedShutdown:false});
  const child = spawn("codex", [
    "app-server", "--listen", "stdio://", "-c", "forced_login_method=\"chatgpt\"",
    "-c", "model_provider=\"openai\"", "-c", "web_search=\"disabled\"", "--enable", "image_generation",
    ...["shell_tool","multi_agent","plugins","apps","hooks","browser_use","computer_use","shell_snapshot"]
      .flatMap(feature => ["--disable",feature]),
  ], {
    cwd:dir, detached:true, stdio:["pipe","pipe","ignore"],
    env:{HOME:dir, PATH:process.env.PATH, CODEX_HOME:codexHome, LANG:"C.UTF-8"},
  });
  const closed = new Promise(resolve => child.once("close", (code, signal) => resolve({code, signal})));
  let failure, image;
  function kill() {
    if (child.pid && child.exitCode === null && child.signalCode === null) {
      try { return process.kill(-child.pid, "SIGKILL"); } catch (e) { if (e.code !== "ESRCH") throw e; }
    }
    return false;
  }
  function stop(code) {
    failure ??= fault(code);
    kill();
  }
  const cancel = () => stop("IMAGE_CANCELLED");
  child.on("error", () => stop("IMAGE_SERVER_CLOSED"));
  child.stdin.on("error", () => stop("IMAGE_SERVER_CLOSED"));
  signal?.addEventListener("abort", cancel, {once:true});
  const timer = setTimeout(() => stop("IMAGE_SERVER_TIMEOUT"), 360000);
  try {
    if (signal?.aborted) throw fault("IMAGE_CANCELLED");
    image = await exchange(child, options);
  } catch (error) {
    throw failure ?? error;
  } finally {
    clearTimeout(timer);
    const closing = performance.now();
    child.stdout.resume();
    child.stdin.end();
    const force = setTimeout(() => { audit.forcedShutdown = kill(); }, 1500);
    const {code, signal:exitSignal} = await closed;
    clearTimeout(force);
    signal?.removeEventListener("abort", cancel);
    audit.exit = code;
    audit.exitSignal = exitSignal;
    audit.shutdownMs = Math.round(performance.now() - closing);
    audit.codexMs = Date.now() - started - (audit.loginMs ?? 0);
  }
  if (failure) throw failure;
  // Only our own cleanup after both terminal notifications may bypass a clean exit.
  const stoppedAfterSuccess = audit.forcedShutdown && audit.exitSignal === "SIGKILL" &&
    audit.completed && audit.tool === "completed" && image?.result;
  if (audit.exit !== 0 && !stoppedAfterSuccess) throw fault("IMAGE_SERVER_CLOSED");
  return image;
}
