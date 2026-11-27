/**
 * A conversation as the kit's Gantt rows, on the conversation's own clock. Four
 * kinds of time, each its own row and never mixed:
 *
 * | Row | Is | Look |
 * |---|---|---|
 * | **Thinking** | the LLM working out what to do, one per converse | blue |
 * | a **tool call** | a tool running | green (red when it failed or was refused) |
 * | **Approval** | the person deciding on a proposed step | amber outline |
 * | **Idle** | nothing happening, between one turn and the next | grey |
 *
 * A **Turn** row only groups its question's thinking and calls; it has no bar of
 * its own, so no stretch of time is drawn twice. Pure: the engine's figures in,
 * rows out, nothing worked out beyond where a bar sits.
 *
 *     const trace = traceOf(detail);
 *     <Gantt rows={trace.rows} spanMs={trace.spanMs} palette={TRACE_PALETTE} />
 *     trace.calls.get("t1.2")  // the call behind a picked row
 */

import type { GanttRow, GanttStatus } from "@invana/ui";
import type { Round, SessionDetail, ToolCall } from "@/assistant/queries";
import { took } from "./format";

/** A turn shows this many rows; more fold its earlier ones behind one line. */
export const MAX_ROWS = 40;

/** Thinking is blue, idle grey; a call's green, red and the approval's amber outline are the Gantt's own. */
export const TRACE_PALETTE = {
	thinking: "bg-info",
	idle: "bg-muted-foreground/30",
};

/** A stretch shorter than this is not drawn as its own row. */
const GAP_MIN_MS = 1000;

/** Where a call sits: its turn, its place in the turn and in the conversation. */
export interface PlacedCall {
	call: ToolCall;
	turn: number;
	question: string;
	index: number;
	startMs: number;
	/** 1-based position among every call of the conversation. */
	position: number;
	/** The blocks of its turn, for the proposals it made. */
	blocks: Record<string, unknown>[];
}

export interface Trace {
	rows: GanttRow[];
	spanMs: number;
	/** Every call, by row key (`t1.2`). */
	calls: Map<string, PlacedCall>;
	/** The call keys in the order they ran, for the sheet's arrows. */
	order: string[];
	/** The turn rows that hold a failed or refused call. */
	failing: string[];
	/** The last answer still waits on the person's decision. */
	approving: boolean;
}

const REFUSED = /denied|forbidden|permission|refus/i;

/** How a call ended, in the Gantt's words: `ok`, a refusal by a rule, or any other error. */
export function callStatus(call: ToolCall): GanttStatus {
	if (call.outcome === "ok") return "succeeded";
	return REFUSED.test(call.outcome) ? "refused" : "failed";
}

const noun = (n: number, one: string, many: string) =>
	`${n} ${n === 1 ? one : many}`;

/** The gap's rows: what the person took to decide, then what was idle. */
function gapRows(
	key: string,
	from: number,
	approval: number,
	idle: number,
): GanttRow[] {
	const rows: GanttRow[] = [];
	if (approval >= GAP_MIN_MS)
		rows.push({
			key: `${key}.approval`,
			label: "Approval",
			summary: "You decided on a proposed step",
			startMs: from,
			durationMs: approval,
			status: "needs_input",
			variant: "outline",
		});
	if (idle >= GAP_MIN_MS)
		rows.push({
			key: `${key}.idle`,
			label: "Idle",
			summary: "Nothing was happening",
			startMs: from + approval,
			durationMs: idle,
			status: "succeeded",
			group: "idle",
		});
	return rows;
}

export function traceOf(detail: SessionDetail): Trace {
	const first = detail.turns[0] ? Date.parse(detail.turns[0].created_at) : 0;
	const calls = new Map<string, PlacedCall>();
	const order: string[] = [];
	const failing: string[] = [];
	const rows: GanttRow[] = [];
	let spanMs = 0;
	let position = 0;
	let lastEnd = 0;

	for (const turn of detail.turns) {
		const turnStart = Date.parse(turn.created_at) - first;
		const tools = turn.tools as unknown as ToolCall[];
		const rounds = (turn.rounds ?? []) as unknown as Round[];
		const turnKey = `t${turn.n}`;
		const placed = new Map<ToolCall, GanttRow>();
		let cursor = turnStart;
		tools.forEach((call, i) => {
			const startMs = call.started_ms ?? cursor;
			cursor = startMs + call.took_ms;
			position += 1;
			const key = `${turnKey}.${i + 1}`;
			calls.set(key, {
				call,
				turn: turn.n,
				question: turn.question,
				index: i,
				startMs,
				position,
				blocks: turn.blocks as Record<string, unknown>[],
			});
			order.push(key);
			spanMs = Math.max(spanMs, startMs + call.took_ms);
			if (call.outcome !== "ok" && !failing.includes(turnKey))
				failing.push(turnKey);
			placed.set(call, {
				key,
				label: call.name,
				summary: call.summary,
				result: call.result,
				startMs,
				durationMs: call.took_ms,
				status: callStatus(call),
			});
		});

		// In the order it happened: each converse, then the calls it asked for.
		const children: GanttRow[] = [];
		const used = new Set<ToolCall>();
		for (const r of rounds) {
			spanMs = Math.max(spanMs, r.started_ms + r.took_ms);
			children.push({
				key: `${turnKey}.think${r.round}`,
				label: "Thinking",
				summary: r.tool_calls
					? `then ${noun(r.tool_calls, "tool call", "tool calls")}`
					: "then the answer",
				startMs: r.started_ms,
				durationMs: r.took_ms,
				status: "succeeded",
				group: "thinking",
			});
			for (const call of tools)
				if (call.round === r.round && placed.has(call)) {
					children.push(placed.get(call) as GanttRow);
					used.add(call);
				}
		}
		for (const call of tools)
			if (!used.has(call)) children.push(placed.get(call) as GanttRow);
		const folded = Math.max(0, children.length - MAX_ROWS);
		if (folded)
			children.splice(0, folded, {
				key: `${turnKey}.fold`,
				label: `${folded} earlier rows`,
				summary: `Past ${MAX_ROWS} rows, the earlier ones fold behind this line.`,
			});

		const running = turn.state === "running";
		const end = turnStart + (running ? 0 : turn.took_ms);
		spanMs = Math.max(spanMs, end);
		const marked =
			turn.state === "stopped" || turn.state === "failed"
				? ` · ${turn.state}`
				: "";
		rows.push(
			...gapRows(
				turnKey,
				turnStart - turn.approval_ms - turn.idle_ms,
				turn.approval_ms,
				turn.idle_ms,
			),
			{
				key: turnKey,
				label: `Turn ${turn.n}${marked}`,
				summary: turn.question,
				duration: running ? "running" : took(turn.took_ms),
				rows: children,
			},
		);
		lastEnd = end;
	}

	const open = detail.approving_ms ?? 0;
	if (detail.approving_ms != null && open > 0) {
		rows.push({
			key: "approval.open",
			label: "Approval",
			summary: "Waiting for your decision",
			startMs: lastEnd,
			durationMs: open,
			status: "needs_input",
			variant: "outline",
		});
		spanMs = Math.max(spanMs, lastEnd + open);
	}
	return {
		rows,
		spanMs,
		calls,
		order,
		failing,
		approving: detail.approving_ms != null,
	};
}
