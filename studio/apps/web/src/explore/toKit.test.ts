import type { WorldDefinitionData } from "@invana/ui";
import { describe, expect, it } from "vitest";
import type { BoardOut, BoardRead } from "./queries";
import { ACTIONS, remedyOf, toKitBoard } from "./toKit";

describe("what a panel that did not fill says to do", () => {
	it("names the way out of the engine's code", () => {
		expect(remedyOf("failed", "plan.timeout")).toMatch(/^Narrow it/);
		expect(remedyOf("refused", "plan.out_of_world")).toMatch(/another World/);
		expect(remedyOf("failed", "source_unavailable")).toMatch(/Retry above/);
	});

	it("falls back to asking the assistant for a refused plan, and a refresh for a failed read", () => {
		expect(remedyOf("refused", "plan.bad_filter")).toMatch(/assistant/);
		expect(remedyOf("failed", undefined)).toMatch(/Refresh/);
	});
});

describe("the board's World chip", () => {
	const board = {
		title: "Hubs",
		spec: { rows: [] },
		world: { id: "w1", name: "eu" },
	} as unknown as BoardOut;
	const ctx = (world?: WorldDefinitionData, read?: BoardRead) => ({
		read,
		reading: false,
		now: 0,
		keys: new Map(),
		colourOf: () => undefined,
		marks: {},
		world,
	});
	const eu: WorldDefinitionData = {
		name: "eu",
		sees: { value: "AirRoutes" },
		action: { id: ACTIONS.openWorld, label: "Open this World in Model" },
	};

	it("is read-only: the World's definition, never a switch", () => {
		const [chip] = toKitBoard(board, ctx(eu)).header?.chips ?? [];
		expect(chip).toMatchObject({ label: "eu", world: eu });
		expect(chip).not.toHaveProperty("picker");
	});

	it("warns when the last read found the neighbourhood too large", () => {
		const read = {
			world: { id: "w1", name: "eu" },
			read_at: "2026-12-16T10:00:00Z",
			stale_at: "2026-12-16T10:15:00Z",
			panels: [
				{
					status: "refused",
					issue: {
						code: "world.too_large",
						message: "World eu reaches more than 5,000 nodes.",
					},
				},
			],
		} as unknown as BoardRead;
		const [chip] = toKitBoard(board, ctx(eu, read)).header?.chips ?? [];
		expect(chip?.world?.warning).toMatchObject({
			kind: "too-large",
			message: "World eu reaches more than 5,000 nodes.",
		});
		expect(chip?.world?.action?.label).toBe("Edit in Model");
	});
});
