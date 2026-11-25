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

export interface EngineStep {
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

/** A step's id in the kit: its proposal and its number, `<proposal>:<n>`. */
export const stepId = (proposal: string, n: number) => `${proposal}:${n}`;

/** What the panel knows beyond the saved turns: proposals as they stand, what is being decided, what was applied. */
export interface LiveState {
	/** Each proposal as the engine reads it now, by id; a turn's block is a snapshot of when it was made. */
	proposals: Map<string, { summary: string; steps: EngineStep[] }>;
	/** The proposal being decided, whose buttons wait. */
	busy: string | null;
	/** Why the last decision on a proposal was refused, by id. */
	errors: Map<string, string>;
	/** Filters applied to Records, as `<turn>:<block index>`. */
	applied: Set<string>;
}

export const NO_LIVE: LiveState = {
	proposals: new Map(),
	busy: null,
	errors: new Map(),
	applied: new Set(),
};

/** Where accepting lands: the drafts of the models the steps change, or a stitch made active. */
function lands(steps: EngineStep[]): string | undefined {
	const models = [
		...new Set(
			steps
				.filter((s) => s.kind !== "stitch.declare")
				.map((s) => s.target.model)
				.filter((m): m is string => typeof m === "string"),
		),
	];
	const stitches = steps.some((s) => s.kind === "stitch.declare");
	const parts = [
		models.length
			? `Lands in the ${models.join(", ")} draft${models.length > 1 ? "s" : ""}; the database changes on Publish`
			: "",
		stitches ? "a stitch is active once accepted" : "",
	].filter(Boolean);
	if (!parts.length) return undefined;
	const text = parts.join("; ");
	return text[0].toUpperCase() + text.slice(1);
}

function step(proposal: string, s: EngineStep, busy: boolean): ProposalStep {
	return {
		id: stepId(proposal, s.n),
		busy,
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

/** The action ids that apply and clear the filters block at `index` of its turn. */
export const applyId = (index: number) => `apply:${index}`;
export const clearId = (index: number) => `clear:${index}`;
/** The action id that opens the board of the `board` block at `index` of its turn. */
export const openBoardId = (index: number) => `open-board:${index}`;
/** The action id that opens the story of the `story` block at `index` of its turn. */
export const openStoryId = (index: number) => `open-story:${index}`;
/** A filters block's key in `LiveState.applied`. */
export const filtersKey = (turn: number, index: number) => `${turn}:${index}`;

/** One engine block as the kit's; a kind the panel does not know is left out. */
function block(
	b: EngineBlock,
	index: number,
	turn: number,
	live: LiveState,
): AnswerTurn["blocks"][number] | null {
	if (b.kind === "text")
		return { kind: "markdown", text: String(b.text ?? "") };
	if (b.kind === "proposal") {
		const id = String(b.id);
		const now = live.proposals.get(id);
		const steps = now?.steps ?? ((b.steps ?? []) as EngineStep[]);
		const spec: BlockOptionsByKind["proposal"] = {
			heading: (now?.summary ?? String(b.summary ?? "")) || undefined,
			steps: steps.map((s) => step(id, s, live.busy === id)),
			consequence: live.errors.get(id) ?? lands(steps),
			actions: [],
		};
		return { kind: "proposal", ...spec };
	}
	if (b.kind === "filters") {
		const total = Number(b.total ?? 0).toLocaleString();
		const applied = live.applied.has(filtersKey(turn, index));
		return {
			kind: "filters",
			target: `${b.model}.${b.type}`,
			filters: filterLines(b),
			note: applied ? `Applied to Records · ${total} match` : `${total} match`,
			noteTone: applied ? "good" : undefined,
			actions: [
				applied
					? { id: clearId(index), label: "Clear", variant: "ghost" }
					: {
							id: applyId(index),
							label: "Apply to Records",
							variant: "primary",
						},
			],
		};
	}
	if (b.kind === "board") {
		const ids = (k: string) => (b[k] as string[] | undefined) ?? [];
		const changes = [
			ids("added").length && `added ${ids("added").join(", ")}`,
			ids("changed").length && `changed ${ids("changed").join(", ")}`,
			ids("removed").length && `removed ${ids("removed").join(", ")}`,
		].filter(Boolean);
		return {
			kind: "caveat",
			label: "Board",
			tone: "info",
			text:
				b.action === "created"
					? `Laid out “${b.title}” in Explore.`
					: `Changed “${b.title}”: ${changes.join("; ") || "nothing"}.`,
			action: { id: openBoardId(index), label: "Open board" },
		};
	}
	if (b.kind === "story") {
		return {
			kind: "caveat",
			label: "Story",
			tone: "info",
			text: `Told the story of “${b.title}”: ${(b.steps as string[] | undefined)?.length ?? 0} steps.`,
			action: { id: openStoryId(index), label: "Open story" },
		};
	}
	return null;
}

function answer(
	turn: PanelTurn,
	llm: string | undefined,
	live: LiveState,
): AnswerTurn {
	const failed = turn.error;
	const blocks = turn.blocks
		.map((b, i) => block(b, i, turn.n, live))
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
	live: LiveState = NO_LIVE,
): ConversationSpec {
	const context: ComposerContext[] = chips.map((c) => ({
		id: chipId(c),
		kind: c.kind,
		label: c.label,
	}));
	return {
		id,
		title,
		composer: {
			placeholder,
			label: "Ask the assistant",
			context,
			hints: false,
		},
		turns: turns.flatMap((t): Turn[] => [
			{
				id: `q${t.n}`,
				role: "analyst",
				text: t.question,
				context: t.context.length ? t.context.map((c) => c.label) : undefined,
				at: t.created_at,
			},
			answer(t, llm, live),
		]),
	};
}
