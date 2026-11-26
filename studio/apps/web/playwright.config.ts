import { defineConfig, devices } from "@playwright/test";

const engine = new URL("../../../engine", import.meta.url).pathname;

/**
 * End-to-end specs against a real engine on the dev database.
 *
 * Both servers are started unless already running. The engine's readiness is
 * checked on 127.0.0.1, where `invana serve` binds; the browser reaches it as
 * `localhost`, the same site as Studio.
 *
 * One worker: the specs share users and each user's place in a Graph, so files
 * in parallel move one another's Continue and last place.
 */
export default defineConfig({
	testDir: "e2e",
	workers: 1,
	globalSetup: "./e2e/global-setup.ts",
	use: { baseURL: "http://localhost:8300", trace: "retain-on-failure" },
	projects: [{ name: "chromium", use: devices["Desktop Chrome"] }],
	webServer: [
		{
			command: "uv run invana serve",
			cwd: engine,
			url: "http://127.0.0.1:8200/health",
			reuseExistingServer: true,
		},
		{
			command: "pnpm dev",
			url: "http://localhost:8300",
			reuseExistingServer: true,
		},
	],
});
