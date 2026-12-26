import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

const fonts = fileURLToPath(new URL("../brand_assets/fonts", import.meta.url));
const logos = fileURLToPath(new URL("../brand_assets/logos", import.meta.url));

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  return {
    plugins: [react(), {
      name: "nunito-license",
      generateBundle() {
        this.emitFile({
          type: "asset",
          fileName: "Nunito-Sans-LICENSE.txt",
          source: readFileSync(`${fonts}/LICENSE`),
        });
      },
    }],
    server: {
      host: "127.0.0.1",
      fs: { allow: [".", fonts, logos] },
      proxy: {
        "/api": {
          target: env.PI_API_TARGET || "http://127.0.0.1:8194",
          // Keep the browser Origin and Host consistent with the local UI guard.
          changeOrigin: false,
        },
      },
    },
    // The local app's CSP only permits same-origin assets.
    build: { outDir: "dist", emptyOutDir: true, assetsInlineLimit: 0 },
  };
});
