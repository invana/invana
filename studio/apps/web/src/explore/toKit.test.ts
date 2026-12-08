import { describe, expect, it } from "vitest";
import { remedyOf } from "./toKit";

describe("what a panel that did not fill says to do", () => {
	it("names the way out of the engine's code", () => {
		expect(remedyOf("failed", "plan.timeout")).toMatch(/^Narrow it/);
		expect(remedyOf("refused", "plan.out_of_world")).toMatch(
			/Change the World/,
		);
		expect(remedyOf("failed", "source_unavailable")).toMatch(/Retry above/);
	});

	it("falls back to asking the assistant for a refused plan, and a refresh for a failed read", () => {
		expect(remedyOf("refused", "plan.bad_filter")).toMatch(/assistant/);
		expect(remedyOf("failed", undefined)).toMatch(/Refresh/);
	});
});
