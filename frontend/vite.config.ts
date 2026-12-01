import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  return {
    plugins: [react()],
    server: {
      host: "127.0.0.1",
      proxy: {
        "/api": {
          target: env.PI_API_TARGET || "http://127.0.0.1:8194",
          // Keep the browser Origin and Host consistent with the local UI guard.
          changeOrigin: false,
        },
      },
    },
    build: { outDir: "dist", emptyOutDir: true },
  };
});
