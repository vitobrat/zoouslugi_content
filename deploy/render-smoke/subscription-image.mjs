// Explicit, owner-operated subscription check. Never run on startup.
import { execFile } from "node:child_process";
import { mkdtemp } from "node:fs/promises";
import { generateCodexImage } from "/app/.pi/lib/codex-image.mjs";

const work = await mkdtemp("/tmp/owner-image-");
process.env.PI_STUDIO_IMAGE_DIR = work;
const run = (file, args, options) => new Promise(resolve => {
  const child = execFile(file, args, { ...options, maxBuffer: 16 * 1024 * 1024 }, (error, stdout, stderr) => {
    resolve({code: error ? 1 : 0, stdout, stderr});
  });
  // Codex reads supplemental input from stdin until EOF, even with a prompt argument.
  child.stdin.end();
});
try {
  const { path } = await generateCodexImage(run, {
    cwd: work, prompt: "One blue ceramic bowl on a white table, no text.",
  });
  console.log(path);
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}
