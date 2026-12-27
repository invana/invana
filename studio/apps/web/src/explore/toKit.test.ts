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

describe("a panel's read time", () => {
	const now = Date.parse("2026-12-16T12:00:00Z");
	const ago = (min: number) => new Date(now - min * 60_000).toISOString();
	const world = { id: null, name: "default" };

	/** The kit's panels for a board whose panels were each read so many minutes ago. */
	function drawn(panels: { id: string; min: number; status?: string }[]) {
		const board = {
			id: "b1",
			title: "Hubs",
			world,
			spec: {
				rows: [{ panels: panels.map((p) => ({ id: p.id, kind: "table" })) }],
			},
		} as unknown as BoardOut;
		const oldest = Math.max(...panels.map((p) => p.min));
		const read = {
			board: "b1",
			world,
			read_at: ago(oldest),
			stale_at: ago(oldest - 15),
			panels: panels.map((p) => ({
				panel: p.id,
				status: p.status ?? "ok",
				world,
				read_at: ago(p.min),
				took_ms: 1,
				nodes: [],
				edges: [],
				rows: [],
			})),
		} as unknown as BoardRead;
		const kit = toKitBoard(board, {
			read,
			reading: false,
			now,
			keys: new Map(),
			colourOf: () => undefined,
			marks: {},
		});
		// Whatever the panel's footer says, its warning with it.
		return Object.fromEntries(
			(kit.rows[0]?.panels ?? []).map((p) => {
				const { footer, footerWarning } = p as {
					footer?: string;
					footerWarning?: string;
				};
				return [p.id, `${footer ?? ""} ${footerWarning ?? ""}`];
			}),
		);
	}

	it("marks the panel read over 15 minutes ago, and not the one read since", () => {
		// A follow-up read one panel again; the other kept its earlier read.
		const said = drawn([
			{ id: "old", min: 22 },
			{ id: "fresh", min: 2 },
		]);

		expect(said.old).toContain("22 min ago");
		expect(said.fresh).not.toMatch(/(min|h) ago/);
		expect(said.fresh?.trim()).toMatch(/\d{1,2}:\d{2}.* · Default · 1 ms$/);
	});

	it("marks a refused panel too, from just past 15 minutes and not before", () => {
		const said = drawn([
			{ id: "over", min: 16, status: "refused" },
			{ id: "under", min: 14 },
		]);

		expect(said.over).toContain("16 min ago");
		expect(said.under).not.toMatch(/(min|h) ago/);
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
