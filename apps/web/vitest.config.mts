import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

// Tests unitaires (src/**/*.test.ts[x]) ; les tests de bout en bout (e2e/) sont lancés par
// Playwright, jamais par Vitest.
export default defineConfig({
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  test: { include: ["src/**/*.test.{ts,tsx}"] },
});
