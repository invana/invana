import { defineProject } from "vitest/config";

export default defineProject({
	test: {
		name: "web",
		include: ["src/**/*.test.{ts,tsx}"],
		// `@invana/themes` imports `@invana/styling/themes.config`, which ships as raw `.ts`;
		// Node will not strip types under node_modules, so vitest transforms both.
		server: { deps: { inline: [/@invana\/(themes|styling)/] } },
	},
});
