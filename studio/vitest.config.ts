import { defineConfig } from "vitest/config";

/**
 * The workspace's unit tests: one run over the app and every package, each a
 * Vitest project with its own config, and one coverage report gated at 80%.
 *
 * Coverage counts every app and package source file, screens (`.tsx`) included.
 * Package logic (`.ts`) holds the 80% gate; screens (`.tsx`) and the app hold a
 * ratchet: raise its floors as tests grow, never lower them. `connector-icons` and `config` hold no logic.
 */
export default defineConfig({
	test: {
		projects: ["apps/*/vitest.config.ts", "packages/*/vitest.config.ts"],
		passWithNoTests: true,
		coverage: {
			provider: "v8",
			reporter: ["text-summary", "html", "json", "json-summary"],
			include: ["apps/*/src/**/*.{ts,tsx}", "packages/*/src/**/*.{ts,tsx}"],
			exclude: [
				"**/*.test.{ts,tsx}",
				"**/*.d.ts",
				"**/index.ts",
				"apps/*/src/main.tsx",
				"packages/connector-icons/**",
			],
			thresholds: {
				// Logic modules: the 80% gate.
				"packages/**/*.ts": {
					lines: 80,
					functions: 80,
					branches: 80,
					statements: 80,
				},
				// Screens and providers: the ratchet. Floors are the baseline of 2026-12-09, rounded down.
				"apps/**": { lines: 5, functions: 3, branches: 4, statements: 5 },
				"packages/**/*.tsx": {
					lines: 0,
					functions: 0,
					branches: 0,
					statements: 0,
				},
			},
		},
	},
});
