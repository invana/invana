import { describe, expect, it } from "vitest";
import { extraSections } from "./extraSections";

const OWN = ["profile", "audit"];
const everyone = () => true;

describe("extraSections", () => {
	it("lists provided sections the user sees, in the order given", () => {
		const sections = [
			{ key: "mcp-clients", visible: everyone },
			{ key: "billing", visible: (u: { admin: boolean }) => u.admin },
		];
		expect(
			extraSections(OWN, sections, { admin: true }).map((s) => s.key),
		).toEqual(["mcp-clients", "billing"]);
	});

	it("drops a section with an Invana key or one the user may not see", () => {
		const sections = [
			{ key: "profile", visible: everyone },
			{ key: "billing", visible: (u: { admin: boolean }) => u.admin },
		];
		expect(extraSections(OWN, sections, { admin: false })).toEqual([]);
	});
});
