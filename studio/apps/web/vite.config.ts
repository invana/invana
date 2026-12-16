import { realpathSync } from "node:fs";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import pkg from "./package.json" with { type: "json" };

const src = (path: string) => new URL(path, import.meta.url).pathname;

/** True when `pnpm link:local` installed this package from a sibling checkout, outside the studio workspace. */
const isLinked = (name: string) => {
	try {
		return !realpathSync(src(`./node_modules/${name}`)).startsWith(
			src("../.."),
		);
	} catch {
		return false;
	}
};

// Linked, the design-kit brings its own React and the canvas checkout its own published kit, so the shared packages
// must resolve once, from here; and canvas-react's pre-bundle would otherwise carry its own themes and ui, so its
// useTheme() could not see Studio's ThemeProvider. Published, there is one copy of each already.
const localLinks = Object.keys(pkg.dependencies).some(
	(name) => name.startsWith("@invana/") && isLinked(name),
);
const KIT = [
	"@invana/ui",
	"@invana/themes",
	"@invana/styling",
	"@invana/forms",
	"@invana/boards",
	"@invana/blocks",
	"@invana/tables",
	"@invana/charts",
	"@invana/editor",
];

// `localhost`, not 127.0.0.1: the engine's refresh cookie is SameSite=Strict,
// so Studio and the engine must be served from the same site.
export default defineConfig({
	plugins: [react(), tailwindcss()],
	define: { __STUDIO_VERSION__: JSON.stringify(pkg.version) },
	resolve: {
		dedupe: localLinks ? ["react", "react-dom", ...KIT] : [],
		alias: { "@": src("./src") },
	},
	// The ELK layout loads `elk-worker.min.js` from beside its own bundle; pre-bundled, that URL points into
	// `.vite/deps` where the worker is not, so it is served as is. Its CommonJS elkjs imports are still pre-bundled.
	optimizeDeps: {
		exclude: ["@invana/graph-layout-elkjs"],
		include: [
			...(localLinks ? ["@invana/themes", "@invana/ui"] : []),
			"@invana/graph-layout-elkjs > elkjs/lib/elk-api.js",
			"@invana/graph-layout-elkjs > elkjs/lib/elk.bundled.js",
		],
	},
	server: { host: "localhost", port: 8300, strictPort: true },
});
