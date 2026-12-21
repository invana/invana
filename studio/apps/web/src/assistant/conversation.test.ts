import { describe, expect, it } from "vitest";
import {
	answer,
	askOf,
	type EngineStep,
	exchange,
	lands,
	loadRows,
	NO_LIVE,
	type PanelRequest,
	type PanelTurn,
	requestsByTurn,
	stepWhat,
	toSpec,
} from "./conversation";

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

describe("answer", () => {
	it("draws a turn with a problem as failed, with the time it ran, never as answered", () => {
		const failed = answer(
			{
				...turn(null, null),
				state: "failed",
				took_ms: 2400,
				error: {
					code: "assistant.stopped",
					detail: "The answer stopped arriving.",
				},
			},
			NO_LIVE,
		);

		expect(failed).toMatchObject({ state: "error", duration: 2400 });
	});
});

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

const step = (kind: string, target: Record<string, unknown>): EngineStep => ({
	n: 1,
	kind,
	target,
	args: {},
	issues: [],
	state: "open",
	reason: null,
});

describe("policy and agent steps", () => {
	it("name the policy, the agent, or both, and say they save as by hand", () => {
		expect(stepWhat({ policy: "Reminders", policy_id: "p" })).toBe("Reminders");
		expect(stepWhat({ policy: "Reminders", agent: "hearing-reminder" })).toBe(
			"Reminders → hearing-reminder",
		);
		expect(stepWhat({ agent: "run-summariser" })).toBe("run-summariser");
		expect(lands([step("policy.change", { policy: "Reminders" })])).toBe(
			"Accepting saves the policy as you would by hand",
		);
		expect(lands([step("agent.create", { agent: "run-summariser" })])).toBe(
			"Accepting saves the agent as you would by hand",
		);
	});

	it("still name a model step by its model, type and property", () => {
		expect(stepWhat({ model: "Air", type: "airport", property: "iata" })).toBe(
			"Air.airport.iata",
		);
	});
});

describe("publish and load steps", () => {
	it("name a load by its dataset and type, and say what its preview found and how its columns map", () => {
		const load = {
			...step("load.run", {
				model: "Air",
				type: "airport",
				connection: "lake",
				dataset: "airports.jsonl",
			}),
			args: {
				mapping: { columns: { code: "code", city: null, name: "name" } },
			},
			preview: { rows: 3, created: 1, updated: 1, unchanged: 1, refused: 0 },
		};
		expect(stepWhat(load.target)).toBe("lake · airports.jsonl → Air.airport");
		expect(loadRows(load)).toEqual([
			{ label: "Rows", value: "3" },
			{ label: "New", value: "1" },
			{ label: "Updated", value: "1" },
			{ label: "Unchanged", value: "1" },
			{ label: "Refused", value: "0" },
			{ label: "code", value: "→ code" },
			{ label: "name", value: "→ name" },
		]);
		expect(lands([step("model.publish", { model: "Air" }), load])).toBe(
			"Accepting a publish makes the draft active, as by hand; an accepted load runs as you and is in Loads, where it can be undone",
		);
	});

	it("leave a load not yet previewed to its issue", () => {
		expect(loadRows(step("load.run", { model: "Air", type: "airport" }))).toBe(
			undefined,
		);
	});
});

describe("tool requests", () => {
	const request = (over: Partial<PanelRequest>): PanelRequest => ({
		id: "r1",
		tool: "find_records",
		connection: null,
		verb: "read",
		arguments: { type: "airport", where: { country: "DE" } },
		expires_at: "2026-12-05T10:00:00Z",
		...over,
	});

	it("draws an approved request after the turn it waited in, as answered for this conversation", () => {
		const r = request({ state: "approved", scope: "session", turn_n: 2 });
		expect(requestsByTurn([r]).get(2)).toEqual([r]);
		expect(askOf(r)).toMatchObject({
			id: "req-r1",
			kind: "ask",
			state: "answered",
			value: "session",
			ask: {
				kind: "approval",
				tool: "find_records",
				verb: "Read",
				args: [
					{ name: "type", value: "airport" },
					{ name: "where", value: '{"country":"DE"}' },
				],
			},
		});
	});

	it("keeps a pending request open with no outcome, and an expired one closed", () => {
		const pending = askOf(request({ connection: "slack", tool: "post" }));
		expect(pending).toMatchObject({ state: "pending", value: undefined });
		expect(pending.ask).toMatchObject({
			tool: "slack › post",
			outcome: undefined,
			busy: false,
		});
		// Being decided, it stays open and its buttons wait.
		expect(askOf(request({}), "r1")).toMatchObject({
			state: "pending",
			ask: { busy: true },
		});
		expect(askOf(request({ state: "expired" })).state).toBe("expired");
	});
});

describe("the World it reads in", () => {
	const world = {
		name: "EU · H1 2026",
		sees: { value: "every model of airways" },
	};

	it("rides on the spec as access, for the Reads in strip", () => {
		const spec = toSpec(
			"s1",
			"Hubs",
			[],
			[],
			"Ask",
			undefined,
			{},
			undefined,
			world,
		);
		expect(spec.access).toEqual({
			kind: "world",
			label: "EU · H1 2026",
			world,
		});
	});

	it("is left out off a page with no World", () => {
		expect(toSpec("s1", "Hubs", [], [], "Ask").access).toBeUndefined();
	});
});
