import { describe, expect, it } from "vitest";
import { exchange, type PanelTurn } from "./conversation";

const turn = (limit: PanelTurn["limit"], limit_at: number | null) =>
	({
		n: 1,
		question: "Read the brief",
		context: [],
		blocks: [{ kind: "text", text: "It says Monday." }],
		tools: [],
		state: "answered",
		took_ms: 10,
		created_at: "2026-12-04T10:00:00Z",
		limit,
		limit_at,
	}) satisfies PanelTurn;

describe("exchange", () => {
	it("notes an answer that ended at its limit", () => {
		const steps = exchange(turn("steps", 8));
		const tokens = exchange(turn("tokens", 20000));
		expect(steps.map((t) => t.role)).toEqual(["analyst", "assistant", "note"]);
		expect(steps[2]).toMatchObject({
			text: "Ended at its limit of 8 tool calls, so this answer may be incomplete.",
		});
		expect(tokens[2]).toMatchObject({
			text: `Ended at its limit of ${(20000).toLocaleString()} tokens, so this answer may be incomplete.`,
		});
	});

	it("adds no note to an answer the LLM gave on its own", () => {
		expect(exchange(turn(null, null)).map((t) => t.role)).toEqual([
			"analyst",
			"assistant",
		]);
	});
});
