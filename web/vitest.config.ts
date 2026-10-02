import { defineConfig } from "vitest/config";
import path from "node:path";

export default defineConfig({
  resolve: { alias: { "@": path.resolve(__dirname, "src") } },
  esbuild: { jsx: "automatic" },
  test: { environment: "jsdom", include: ["src/**/*.test.{ts,tsx}"], setupFiles: ["./src/test/setup.ts"],
    // next-intl importe « next/server » sans extension : Vite doit le transformer pour le résoudre
    server: { deps: { inline: ["next-intl"] } } },
});
