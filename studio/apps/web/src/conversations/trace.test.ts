import { describe, expect, it } from "vitest";
import type { SessionDetail } from "@/assistant/queries";
import { callStatus, MAX_ROWS, traceOf } from "./trace";

const call = (
	name: string,
	outcome: string,
	started_ms: number,
	round = 0,
) => ({
	name,
	arguments: {},
	outcome,
	took_ms: 100,
	started_ms,
	round,
});
const think = (
	round: number,
	started_ms: number,
	took_ms: number,
	tool_calls: number,
) => ({
	round,
	started_ms,
	took_ms,
	tokens_in: 10,
	tokens_out: 5,
	tool_calls,
});

function detail(
	turns: Record<string, unknown>[],
	rest: Record<string, unknown> = {},
): SessionDetail {
	return {
		turns: turns.map((t, i) => ({
			n: i + 1,
			question: `q${i + 1}`,
			state: "answered",
			took_ms: 5000,
			created_at: new Date(Date.UTC(2026, 10, 27, 10, 0, i * 30)).toISOString(),
			tools: [],
			rounds: [],
			approval_ms: 0,
			idle_ms: 0,
			...t,
		})),
		...rest,
	} as unknown as SessionDetail;
}

describe("traceOf", () => {
	it("draws thinking, tool calls, approval and idle as separate rows and no bar on the turn", () => {
		const trace = traceOf(
			detail([
				{
					rounds: [think(0, 200, 800, 2), think(1, 4000, 900, 0)],
					tools: [
						call("get_model", "ok", 1000),
						call("read_records", "denied_by_world", 3000),
					],
				},
				{
					approval_ms: 10_000,
					idle_ms: 15_000,
					tools: [call("propose_step", "ok", 31_000)],
				},
			]),
		);

		expect(trace.rows.map((r) => r.key)).toEqual([
			"t1",
			"t2.approval",
			"t2.idle",
			"t2",
		]);
		const turn = trace.rows[0];
		expect([turn?.startMs, turn?.durationMs]).toEqual([undefined, undefined]);
		expect(turn?.rows?.map((r) => [r.key, r.group ?? r.status])).toEqual([
			["t1.think0", "thinking"],
			["t1.1", "succeeded"],
			["t1.2", "refused"],
			["t1.think1", "thinking"],
		]);
		expect(trace.rows[1]).toMatchObject({
			status: "needs_input",
			variant: "outline",
			startMs: 5000,
			durationMs: 10_000,
		});
		expect(trace.rows[2]).toMatchObject({
			group: "idle",
			startMs: 15_000,
			durationMs: 15_000,
		});
		expect(trace.order).toEqual(["t1.1", "t1.2", "t2.1"]);
		expect(trace.calls.get("t1.2")?.position).toBe(2);
		expect(trace.failing).toEqual(["t1"]);
		expect(trace.spanMs).toBe(35_000);
	});

	it("draws an answer that still waits on a decision as an open approval after the last turn", () => {
		const trace = traceOf(detail([{}], { approving_ms: 20_000 }));

		expect(trace.approving).toBe(true);
		expect(trace.rows.at(-1)).toMatchObject({
			status: "needs_input",
			startMs: 5000,
			durationMs: 20_000,
		});
		expect(trace.spanMs).toBe(25_000);
	});

	it("folds the earlier rows of a long turn behind one line but still orders every call", () => {
		const many = Array.from({ length: MAX_ROWS + 5 }, (_, i) =>
			call("profile_property", "ok", i * 10),
		);
		const trace = traceOf(detail([{ tools: many }]));

		expect(trace.rows[0]?.rows).toHaveLength(MAX_ROWS + 1);
		expect(trace.rows[0]?.rows?.[0]?.label).toBe("5 earlier rows");
		expect(trace.order).toHaveLength(MAX_ROWS + 5);
	});
});

describe("callStatus", () => {
	it("tells a refusal by a rule from a failure", () => {
		expect(callStatus(call("x", "ok", 0))).toBe("succeeded");
		expect(callStatus(call("x", "permission_denied", 0))).toBe("refused");
		expect(callStatus(call("x", "timeout", 0))).toBe("failed");
	});
});
