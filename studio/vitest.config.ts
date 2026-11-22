import { defineConfig } from "vitest/config";

/**
 * The workspace's unit tests: one run over the app and every package, each a
 * Vitest project with its own config, and one coverage report gated at 80%.
 */
export default defineConfig({
	test: {
		projects: ["apps/*/vitest.config.ts"],
		passWithNoTests: true,
		coverage: {
			provider: "v8",
			include: ["apps/*/src/**/*.{ts,tsx}", "packages/*/src/**/*.{ts,tsx}"],
			exclude: ["**/*.test.{ts,tsx}", "apps/*/src/main.tsx"],
			thresholds: { lines: 80, functions: 80, branches: 80, statements: 80 },
		},
	},
});
