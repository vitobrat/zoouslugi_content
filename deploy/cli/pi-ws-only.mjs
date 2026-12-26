/** Restrict the pinned Pi 1.10.0 Codex CLI transport to one WS attempt. */
import { createHash } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";

const original = "aab0bd81ea718d3ee04b2d17ad8c7bd6f78b98432aa3ccfd966cbd23317637b8";
const restricted = "e21ad954c08b7bedff0a2566bb91e45e721176419e9f80eb68868ce6dc533d2d";

function verify(bytes, expected) {
  const actual = createHash("sha256").update(bytes).digest("hex");
  if (actual !== expected) {
    throw new Error(`Unexpected Pi transport SHA-256: ${actual}; expected ${expected}`);
  }
}

const [input, output] = process.argv.slice(2);
if (process.argv.length !== 4) throw new Error("Usage: node pi-ws-only.mjs INPUT OUTPUT");
const bytes = readFileSync(input);
verify(bytes, original);
let source = bytes.toString("utf8");

function anchor(text) {
  const index = source.indexOf(text);
  if (index < 0 || index !== source.lastIndexOf(text)) {
    throw new Error(`Expected one Pi transport anchor: ${text}`);
  }
  return index;
}

function replaceUntil(first, next, replacement) {
  const start = anchor(first);
  const end = anchor(next);
  if (end <= start) throw new Error("Unexpected Pi transport layout");
  source = source.slice(0, start) + replacement + source.slice(end);
}

// Keep Pi's WS call and outer error handler. Remove the retry loop and SSE path.
replaceUntil("if(websocketDisabledForSession&&", "if(await processWebSocketStream(",
  `if(transport==="sse"||websocketDisabledForSession)throw new Error("WebSocket transport required");`);
replaceUntil("return}catch(error){let aborted=", "}catch(error){output.stopReason=", "");
replaceUntil("websocketStarted=!0,", "startEmitted||(", "");

// Check after serialization, inside Pi's socket release try/finally.
const serialize = anchor("if(socket.send(") + "if(socket.send(".length;
const end = anchor("),await processResponsesStream(startWebSocket");
const frame = source.slice(serialize, end);
replaceUntil("if(socket.send(", "await processResponsesStream(startWebSocket",
  `const frame=${frame};` +
  `if(options?.signal?.aborted)throw new Error("Request was aborted");` +
  `if(socket.readyState!==1)throw new Error("WebSocket closed before send");` +
  `socket.send(frame);if(`);

verify(source, restricted);
writeFileSync(output, source, { flag: "wx", mode: 0o644 });
