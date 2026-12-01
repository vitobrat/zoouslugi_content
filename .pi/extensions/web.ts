import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { join } from "node:path";

export default function studioWeb(pi: ExtensionAPI) {
  for (const search of [true, false]) {
    pi.registerTool({
      name: search ? "websearch" : "webfetch",
      label: search ? "Search the public web" : "Read public URL",
      description: search ? "Search DuckDuckGo Lite or Bing RSS and return titles and URLs." :
        "Read text or HTML from a public HTTP(S) URL directly.",
      parameters: search ? Type.Object({ query: Type.String({ minLength: 1, maxLength: 4096 }) })
        : Type.Object({ url: Type.String({ minLength: 1, maxLength: 8192 }) }),
      async execute(_id, args, signal, _update, ctx) {
        const result = await pi.exec(join(ctx.cwd, ".venv/bin/python"), ["-I",
          join(ctx.cwd, "pi_runtime/public_web.py"), search ? "search" : "fetch",
          "query" in args ? args.query : args.url], { cwd: ctx.cwd, signal, timeout: 50000 });
        if (result.code !== 0) throw new Error(result.stderr.trim().slice(-600) || "Internet request failed.");
        return { content: [{ type: "text", text: result.stdout }], details: {} };
      },
    });
  }
}
