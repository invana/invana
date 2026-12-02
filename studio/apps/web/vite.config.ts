import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import pkg from "./package.json" with { type: "json" };

const src = (path: string) => new URL(path, import.meta.url).pathname;

// `localhost`, not 127.0.0.1: the engine's refresh cookie is SameSite=Strict,
// so Studio and the engine must be served from the same site.
export default defineConfig({
	plugins: [react(), tailwindcss()],
	define: { __STUDIO_VERSION__: JSON.stringify(pkg.version) },
	resolve: {
		alias: { "@": src("./src") },
	},
	server: { host: "localhost", port: 8300, strictPort: true },
});
