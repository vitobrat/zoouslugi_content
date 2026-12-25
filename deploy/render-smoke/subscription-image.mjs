// Explicit, owner-operated subscription check. Never run on startup.
import { mkdtemp } from "node:fs/promises";
import { generateCodexImage } from "/app/.pi/lib/codex-image.mjs";

const work = await mkdtemp("/tmp/owner-image-");
process.env.PI_STUDIO_IMAGE_DIR = work;
try {
  const { path } = await generateCodexImage({
    cwd: work, prompt: "One blue ceramic bowl on a white table, no text.",
  });
  console.log(path);
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}
