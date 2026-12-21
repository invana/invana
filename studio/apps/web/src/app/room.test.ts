import { describe, expect, it } from "vitest";
import { assistantBounds, MIN_MAIN, makeRoom, TREE } from "./room";

const none = { tree: false, rail: false };

describe("makeRoom", () => {
	it("folds the tree column first, then the views column, when the main content is too narrow", () => {
		const first = makeRoom({
			main: 600,
			treeShown: true,
			railOpen: true,
			auto: none,
		});
		expect(first).toEqual({ tree: true, rail: false });
		const second = makeRoom({
			main: 600,
			treeShown: false,
			railOpen: true,
			auto: first,
		});
		expect(second).toEqual({ tree: true, rail: true });
	});

	it("brings a column back only when it fits again, the last folded first", () => {
		const both = { tree: true, rail: true };
		expect(
			makeRoom({
				main: MIN_MAIN + 10,
				treeShown: false,
				railOpen: false,
				auto: both,
			}),
		).toEqual(both);
		const railBack = makeRoom({
			main: 900,
			treeShown: false,
			railOpen: false,
			auto: both,
		});
		expect(railBack).toEqual({ tree: true, rail: false });
		expect(
			makeRoom({
				main: MIN_MAIN + TREE,
				treeShown: false,
				railOpen: true,
				auto: railBack,
			}),
		).toEqual(none);
	});

	it("never unfolds what the person folded", () => {
		expect(
			makeRoom({ main: 1400, treeShown: false, railOpen: false, auto: none }),
		).toEqual(none);
	});
});

describe("assistantBounds", () => {
	it("keeps the main content at its narrowest with both columns folded", () => {
		expect(assistantBounds(1920)).toEqual({ min: 320, first: 400, max: 960 });
		expect(assistantBounds(1280).max).toBe(1280 - 56 - MIN_MAIN);
		expect(assistantBounds(900)).toEqual({ min: 320, first: 320, max: 320 });
	});
});
