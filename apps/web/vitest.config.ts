import path from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

/**
 * First test setup in this repo — added alongside the tenant Collections
 * UI, whose phone/amount/status logic is exactly the kind of thing that
 * must not be verified by clicking around a dashboard.
 */
export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./vitest.setup.ts"],
    // user-event typing in jsdom is slow; under parallel load (e.g. the API
    // suite or a production build running alongside) the 5s default flakes.
    testTimeout: 30_000,
    include: ["**/*.test.ts", "**/*.test.tsx"],
    exclude: ["node_modules/**", ".next/**"],
  },
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "."),
    },
  },
});
