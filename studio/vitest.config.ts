import { defineConfig } from "vitest/config";

/**
 * The workspace's unit tests: one run over the app and every package, each a
 * Vitest project with its own config, and one coverage report gated at 80%.
 *
 * Coverage counts the packages' logic modules (`.ts`). Screens (`.tsx`) are
 * covered by the Playwright specs, against a real engine.
 */
export default defineConfig({
	test: {
		projects: ["apps/*/vitest.config.ts", "packages/*/vitest.config.ts"],
		passWithNoTests: true,
		coverage: {
			provider: "v8",
			include: ["packages/*/src/**/*.ts"],
			exclude: ["**/*.test.ts", "**/*.d.ts", "packages/*/src/index.ts"],
			thresholds: { lines: 80, functions: 80, branches: 80, statements: 80 },
		},
	},
});
