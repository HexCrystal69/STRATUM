import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://localhost:8000",
        changeOrigin: false,
      },
      "/health": {
        target: "http://localhost:8000",
        changeOrigin: false,
      },
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: "./src/test/setup.ts",
    globals: true,
    exclude: ["node_modules", "dist", "tests/e2e"],
    coverage: {
      provider: "v8",
      reporter: ["text", "json-summary"],
      reportsDirectory: "./coverage",
      // Frozen critical first-party logic scope (Phase 11A):
      // auth/CSRF/API client, auth context, shared safe-render components, router shell.
      // Only generated OpenAPI schema types, test harness, and CSS are excluded.
      include: [
        "src/api/client.ts",
        "src/features/auth/AuthContext.tsx",
        "src/components/ErrorAlert.tsx",
        "src/components/StatusBadge.tsx",
        "src/App.tsx",
      ],
      exclude: [
        "src/api/generated/**",
        "src/test/**",
        "src/main.tsx",
      ],
    },
  },
});
