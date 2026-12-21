import { describe, expect, it } from "vitest";
import type { Change } from "./queries";
import { changeOf } from "./staged";

const change = (c: Partial<Change>): Change =>
	({
		kind: "changed",
		target: "property",
		key: "k",
		where: "",
		...c,
	}) as Change;

describe("changeOf", () => {
	it("marks a type the draft adds", () => {
		expect(
			changeOf(
				[change({ kind: "added", target: "node_type", where: "Terminal" })],
				"Terminal",
			),
		).toBe("added");
	});

	it("marks a type whose properties change", () => {
		expect(
			changeOf([change({ kind: "added", where: "airport.icao" })], "airport"),
		).toBe("changed");
	});

	it("leaves an untouched type, and does not match a prefix of another name", () => {
		expect(changeOf([change({ where: "airports.x" })], "airport")).toBeNull();
		expect(changeOf(undefined, "airport")).toBeNull();
	});

	it("draws no mark for a removed type", () => {
		expect(
			changeOf(
				[change({ kind: "removed", target: "node_type", where: "Gate" })],
				"Gate",
			),
		).toBeNull();
	});
});
