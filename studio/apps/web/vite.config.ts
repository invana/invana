import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const src = (path: string) => new URL(path, import.meta.url).pathname;

// `localhost`, not 127.0.0.1: the engine's refresh cookie is SameSite=Strict,
// so Studio and the engine must be served from the same site.
export default defineConfig({
	plugins: [react(), tailwindcss()],
	resolve: {
		// LOCAL ONLY — revert before commit: the linked design-kit brings its own React.
		dedupe: ["react", "react-dom"],
		alias: {
			"@": src("./src"),
			// @invana/themes 0.0.36 imports `cn` from `@invana/ui/lib/utils`, a path
			// @invana/ui 0.0.36 does not export; `cn` is on its main entry. Remove
			// once design-kit ships the fix.
			"@invana/ui/lib/utils": src("./node_modules/@invana/ui/dist/index.js"),
		},
	},
	server: { host: "localhost", port: 8300, strictPort: true },
});
