import { resolve } from "node:path"
import tailwindcss from "@tailwindcss/vite"
import react from "@vitejs/plugin-react"
import { defineConfig } from "vite"

const service = process.env.DOCK_URL ?? "http://127.0.0.1:8790"

// The finished page goes into the service, so people who only use agent-dock need no Node.
export default defineConfig({
  base: "/page/",
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": resolve(import.meta.dirname, "./src") } },
  build: {
    outDir: resolve(import.meta.dirname, "../src/dock/page"),
    emptyOutDir: true,
    assetsInlineLimit: 0, // the content policy takes no data: addresses
    license: { fileName: "licenses.md" },
    chunkSizeWarningLimit: 1500,
    rolldownOptions: {
      input: {
        page: resolve(import.meta.dirname, "index.html"),
        chat: resolve(import.meta.dirname, "chat.html"), // for other people
      },
      output: {
        entryFileNames: "[name].js",
        chunkFileNames: "[name].js",
        assetFileNames: "[name][extname]",
      },
    },
  },
  server: {
    proxy: Object.fromEntries(
      [
        "/agents",
        "/runs",
        "/errors",
        "/keys",
        "/share-address",
        "/programs",
        "/folders",
        "/bring",
        "/mcp",
      ].map((path) => [
        path,
        // The service compares Host with Origin before it lets the page write.
        { target: service, changeOrigin: false },
      ])
    ),
  },
})
