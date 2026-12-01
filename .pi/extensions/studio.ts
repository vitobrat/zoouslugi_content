import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { generateCodexImage } from "../lib/codex-image.mjs";

export default function studio(pi: ExtensionAPI) {
  let imageFailed = false;
  pi.registerTool({
    name: "question",
    label: "Question",
    description: "Ask a human for input in the interactive terminal.",
    parameters: Type.Object({ question: Type.String({ minLength: 1 }) }),
    async execute(_id, { question }, _signal, _update, ctx) {
      if (ctx.mode !== "tui") throw new Error("No terminal attached. Ask the user in your reply.");
      const answer = await ctx.ui.input(question);
      return { content: [{ type: "text", text: answer ?? "Cancelled" }], details: {} };
    },
  });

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
      if (imageFailed && ctx.mode !== "tui") throw new Error("Повторная генерация после ошибки не отправлена.");
      try {
        const details = await generateCodexImage((cmd, args, opts) => pi.exec(cmd, args, opts),
          { cwd: ctx.cwd, prompt, reference, signal });
        return { content: [{ type: "text", text: details.path }], details };
      } catch (error) {
        imageFailed = true;
        throw error;
      }
    },
  });
}
