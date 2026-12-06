import { describe, expect, it } from "vitest";
import { returnTo } from "./returnTo";

describe("returnTo", () => {
	it("keeps the query and hash of the page sign-in turned away", () => {
		expect(
			returnTo({ pathname: "/consent", search: "?request=abc", hash: "#top" }),
		).toBe("/consent?request=abc#top");
	});

	it("is home when no page was turned away", () => {
		expect(returnTo(undefined)).toBe("/");
	});
});
