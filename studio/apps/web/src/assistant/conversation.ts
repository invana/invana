/**
 * A session as the kit's `ChatSession` draws it: each engine turn becomes the
 * person's question and the assistant's answer, its tool calls the answer's
 * steps, and its blocks the kit's — `text` as `markdown`, `proposal` with its
 * `steps`, `filters` with Apply to Records.
 *
 *     const spec = toSpec(title, turns, chips, llm);
 *     <ChatSession spec={spec} … />
 *
 * Every figure is the engine's; this only words it.
 */
import type {
	AnswerTurn,
	ComposerContext,
	ConversationSpec,
	Turn,
} from "@invana/assistant";
import type {
	BlockOptionsByKind,
	ProposalStep,
	ProposalStepState,
	TraceStep,
} from "@invana/blocks";
import type { EngineBlock, ToolCall, TurnOut } from "./queries";

/** What the person added for the assistant to look at, as the engine keeps it. */
export interface ContextChip {
	kind: string;
	ref: string;
	label: string;
}

/** A turn as the panel holds it: a saved one, or the one streaming, with why it failed. */
export interface PanelTurn {
	n: number;
	question: string;
	context: ContextChip[];
	blocks: EngineBlock[];
	tools: ToolCall[];
	state: TurnOut["state"];
	took_ms: number;
	created_at: string;
	tokens_in?: number;
	tokens_out?: number;
	error?: { code: string; detail: string };
}

/** A saved turn; its JSON columns are the engine's chips, blocks and tool calls. */
export function fromSaved(t: TurnOut): PanelTurn {
	return {
		...t,
		context: t.context as unknown as ContextChip[],
		blocks: t.blocks as EngineBlock[],
		tools: t.tools as unknown as ToolCall[],
	};
}

/** Refusals an admin fixes in Settings › Connections; the answer links there. */
export const FIXED_IN_SETTINGS = new Set([
	"assistant.no_llm",
	"assistant.llm_no_tools",
	"permission_denied",
]);

export const OPEN_SETTINGS = "open-settings";

const REMEDY: Record<string, string> = {
	"assistant.no_llm":
		"An admin switches an LLM on in Settings › Connections › an LLM provider › LLMs, and picks it as the assistant's default.",
	"assistant.llm_no_tools":
		"The assistant reads the Graph through tools, so it needs an LLM that takes them. Pick another above.",
	permission_denied:
		"Your role may not use this LLM. Pick another above, or ask an admin in Settings › Connections.",
	"assistant.busy": "Wait for its answer, or stop it.",
};

const STATE: Record<TurnOut["state"], AnswerTurn["state"]> = {
	running: "running",
	answered: "complete",
	stopped: "stopped",
	failed: "error",
};

/** A tool call's arguments in one line: `model Air · type airport`. */
function argsLine(args: Record<string, unknown> | undefined): string {
	if (!args) return "";
	return Object.entries(args)
		.filter(([, v]) => v !== null && v !== undefined && v !== "")
		.map(
			([k, v]) =>
				`${k} ${typeof v === "object" ? JSON.stringify(v) : String(v)}`,
		)
		.join(" · ");
}

function trace(tools: ToolCall[]): TraceStep[] {
	return tools.map((t, i) => ({
		id: `t${i + 1}`,
		label: t.name,
		key: t.name,
		detail: argsLine(t.arguments),
		state: t.outcome === "ok" ? "done" : "failed",
		error: t.outcome === "ok" ? undefined : t.outcome,
		duration: t.took_ms,
	}));
}

interface EngineStep {
	n: number;
	kind: string;
	target: Record<string, unknown>;
	args: Record<string, unknown>;
	issues: string[];
	state: ProposalStepState;
	reason: string | null;
}

/** What a step changes: `Air.airport.iata`, `Twitter.Hashtag → Air.airport`. */
export function stepWhat(target: Record<string, unknown>): string {
	if (target.from && target.to) return `${target.from} → ${target.to}`;
	return [target.model, target.type, target.property]
		.filter((part) => typeof part === "string" && part)
		.join(".");
}

function step(s: EngineStep): ProposalStep {
	return {
		id: String(s.n),
		kind: s.kind,
		what: stepWhat(s.target),
		note: s.reason ?? (argsLine(s.args) || undefined),
		issues: s.issues.length ? s.issues : undefined,
		state: s.state,
	};
}

/** The filters as they read: `country = DE`, `contains “Dub”`. */
function filterLines(block: EngineBlock): string[] {
	const where = (block.where ?? {}) as Record<string, string>;
	const lines = Object.entries(where).map(([k, v]) => `${k} = ${v}`);
	if (block.q) lines.push(`contains “${block.q}”`);
	return lines;
}

/** The action id that applies the filters block at `index` of its turn. */
export const applyId = (index: number) => `apply:${index}`;

/** One engine block as the kit's; a kind the panel does not know is left out. */
function block(
	b: EngineBlock,
	index: number,
): AnswerTurn["blocks"][number] | null {
	if (b.kind === "text")
		return { kind: "markdown", text: String(b.text ?? "") };
	if (b.kind === "proposal") {
		const spec: BlockOptionsByKind["proposal"] = {
			heading: String(b.summary ?? "") || undefined,
			steps: ((b.steps ?? []) as EngineStep[]).map(step),
			actions: [],
		};
		return { kind: "proposal", ...spec };
	}
	if (b.kind === "filters") {
		const total = Number(b.total ?? 0);
		return {
			kind: "filters",
			target: `${b.model}.${b.type}`,
			filters: filterLines(b),
			note: `${total.toLocaleString()} match`,
			actions: [
				{ id: applyId(index), label: "Apply to Records", variant: "primary" },
			],
		};
	}
	return null;
}

function answer(turn: PanelTurn, llm: string | undefined): AnswerTurn {
	const failed = turn.error;
	const blocks = turn.blocks
		.map((b, i) => block(b, i))
		.filter((b): b is NonNullable<typeof b> => b !== null);
	const tokens =
		turn.tokens_in !== undefined && turn.state !== "running"
			? `${turn.tokens_in.toLocaleString()} in · ${(turn.tokens_out ?? 0).toLocaleString()} out`
			: undefined;
	return {
		id: `a${turn.n}`,
		role: "assistant",
		kind: "answer",
		state: failed ? "cannot" : STATE[turn.state],
		trace: turn.tools.length ? trace(turn.tools) : undefined,
		blocks: failed
			? [
					{
						kind: "cannot",
						reason: failed.detail,
						remedy:
							REMEDY[failed.code] ?? "Try again, or start a new conversation.",
					},
				]
			: turn.state === "failed" && !blocks.length
				? [
						{
							kind: "cannot",
							reason: "This turn failed before it answered.",
							remedy: "Ask again.",
						},
					]
				: blocks,
		outcome:
			failed && FIXED_IN_SETTINGS.has(failed.code)
				? {
						actions: [
							{
								id: OPEN_SETTINGS,
								label: "Open Settings › Connections",
								variant: "link",
							},
						],
					}
				: undefined,
		startedAt: turn.created_at,
		duration: turn.state === "running" ? undefined : turn.took_ms,
		meta: [llm, tokens].filter(Boolean).join(" · ") || undefined,
	};
}

/** The chip's id in the composer: its kind and its ref. */
export const chipId = (c: ContextChip) => `${c.kind}:${c.ref}`;

/** The whole conversation for `ChatSession`. */
export function toSpec(
	id: string,
	title: string | undefined,
	turns: PanelTurn[],
	chips: ContextChip[],
	llm: string | undefined,
	placeholder: string,
): ConversationSpec {
	const context: ComposerContext[] = chips.map((c) => ({
		id: chipId(c),
		kind: c.kind,
		label: c.label,
	}));
	return {
		id,
		title,
		composer: { placeholder, context, hints: false },
		turns: turns.flatMap((t): Turn[] => [
			{
				id: `q${t.n}`,
				role: "analyst",
				text: t.question,
				context: t.context.length ? t.context.map((c) => c.label) : undefined,
				at: t.created_at,
			},
			answer(t, llm),
		]),
	};
}
