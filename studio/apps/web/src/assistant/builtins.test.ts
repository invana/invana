import { describe, expect, it } from "vitest";
import { builtinOf } from "./builtins";

describe("builtinOf", () => {
	it("picks the built-in of the product the route is in", () => {
		expect(builtinOf("/g/airways/explore/boards/b1")).toBe("explore");
		expect(builtinOf("/g/airways/model/records/Air/airport")).toBe("model");
		expect(builtinOf("/access/policies/p1")).toBe("access");
		expect(builtinOf("/agents/runs")).toBe("agents");
	});

	it("is null anywhere else", () => {
		expect(builtinOf("/")).toBeNull();
		expect(builtinOf("/g/airways")).toBeNull();
		expect(builtinOf("/accessible")).toBeNull();
		expect(builtinOf("/admin/agents")).toBeNull();
	});
});
