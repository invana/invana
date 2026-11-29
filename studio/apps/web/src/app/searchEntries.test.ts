import { describe, expect, it } from "vitest";
import {
	type Entry,
	grouped,
	jumpBackIn,
	readPrefix,
	views,
} from "./searchEntries";

const entry = (
	name: string,
	path: string,
	kind: Entry["kind"] = "board",
): Entry => ({
	value: name,
	kind,
	name,
	detail: "",
	path,
});

describe("search", () => {
	it("reads a prefix at the start as a filter, and the text after it", () => {
		expect(readPrefix("b: hub")).toEqual({ filter: "board", q: "hub" });
		expect(readPrefix("t:Air")).toEqual({ filter: "type", q: "Air" });
		expect(readPrefix("hub b:")).toBeNull();
		expect(readPrefix("x: hub")).toBeNull();
	});

	it("jumps back to the four latest places that are not the page open", () => {
		const recent = ["a", "b", "c", "d", "e"].map((n) =>
			entry(n, `/g/airways/explore/boards/${n}?world=eu`),
		);
		expect(
			jumpBackIn(recent, "/g/airways/explore/boards/a").map((e) => e.name),
		).toEqual(["b", "c", "d", "e"]);
	});

	it("keeps the engine's order: the first is the Top hit, the rest under their headings", () => {
		const [explore] = views("airways");
		const { top, groups } = grouped([
			entry("Airport", "/t", "type"),
			entry("Busiest airports", "/b", "board"),
			entry("Air travel", "/m", "model"),
			explore,
		]);
		expect(top?.name).toBe("Airport");
		expect(
			groups.map((g) => [g.heading, g.entries.map((e) => e.name)]),
		).toEqual([
			["Model", ["Air travel"]],
			["Explore", ["Busiest airports"]],
			["Views", ["Explore"]],
		]);
	});
});
