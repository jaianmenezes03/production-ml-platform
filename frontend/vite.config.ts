import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin, type ProxyOptions } from "vite";

// They have no VITE_ prefix and only this file reads them, so the key never reaches the browser.
const { FRAUD_CONSOLE_API_URL: address, FRAUD_CONSOLE_API_KEY: key } = process.env;

const api: ProxyOptions = {
  target: address ?? "http://127.0.0.1:8000",
  rewrite: (path) => path.replace(/^\/api/, ""),
  configure: (proxy) => {
    proxy.on("proxyReq", (toService, request) => {
      toService.removeHeader("X-API-Key");
      // Another site open in the same browser could also send requests to this address.
      if (key && request.headers["sec-fetch-site"] === "same-origin") {
        toService.setHeader("X-API-Key", key);
      }
    });
  },
};

// Servers of two modes can run at the same time. In one folder, each would delete the packages that only the other uses.
const cacheOfEachMode: Plugin = {
  name: "cache-of-each-mode",
  config: (_, { mode }) => ({ cacheDir: `node_modules/.vite/${mode}` }),
};

const local = { host: "127.0.0.1", strictPort: true, proxy: { "^/api/": api } };

export default defineConfig({
  plugins: [react(), tailwindcss(), cacheOfEachMode],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: { ...local, port: 5173 },
  preview: { ...local, port: 4173 },
});
