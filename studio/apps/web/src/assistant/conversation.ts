/**
 * A session as the kit's `ChatSession` draws it: each engine turn becomes the
 * person's question and the assistant's answer, its tool calls the answer's
 * steps, and its blocks the kit's — `text` as `markdown`, `proposal` with its
 * `steps` (model, publish, load, stitch, policy and agent kinds alike), `filters` with Apply
 * to Records, `hidden` (what a policy kept from the LLM) as `alert`s first. A tool request (a call its job sets to **Ask**) is the kit's
 * `approval` ask after the turn it waits in: pending, approved, denied or expired.
 *
 *     const spec = toSpec(id, title, turns, chips, placeholder);
 *     <ChatSession spec={spec} … />
 *
 * Every figure is the engine's; this only words it.
 */
import type {
	AnswerTurn,
	AskTurn,
	ComposerContext,
	ComposerSpec,
	ConversationSpec,
	RunReport,
	Turn,
} from "@invana/assistant";
import type {
	BlockOptionsByKind,
	ProposalStep,
	ProposalStepState,
	TraceIoRow,
	TraceStep,
} from "@invana/blocks";
import type { WorldDefinitionData } from "@invana/ui";
import { type ProblemLike, problemAlert } from "../app/problems";
import { inAnswer } from "./hidden";
import type {
	EngineBlock,
	Hidden,
	HiddenFromLlm,
	RequestOut,
	ToolCall,
	ToolRequest,
	TurnOut,
} from "./queries";

/** What the person added for the assistant to look at, as the engine keeps it. */
export interface ContextChip {
	kind: string;
	ref: string;
	label: string;
}

/** A turn as the panel holds it: a saved one, or the one streaming, with why it failed. */
export interface PanelTurn {
	/** The session it belongs to: a fork's parent for a turn it reads from there; none while it streams. */
	session_id?: string;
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
	/** The turn in counters, the engine's; none while it streams. */
	report?: TurnOut["report"];
	/** The limit it ended at, and that limit's value then. */
	limit?: TurnOut["limit"];
	limit_at?: number | null;
	error?: ProblemLike;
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

const STATE: Record<TurnOut["state"], AnswerTurn["state"]> = {
	running: "running",
	answered: "complete",
	stopped: "stopped",
	failed: "error",
	waiting: "running", // a tool call waits for the person's approval: a `waiting` step says so
};

/** A tool request as the panel draws it: as its turn streamed it, or as the engine lists it (with its turn). */
export type PanelRequest = ToolRequest &
	Partial<
		Pick<RequestOut, "state" | "scope" | "decided_at" | "created_at" | "turn_n">
	>;

const VERB: Record<string, string> = {
	read: "Read",
	create: "Create",
	update: "Update",
	delete: "Delete",
};

/** A time of day, `09:03`. */
const clock = (at: string) =>
	new Date(at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

/** The kit's approval card for a request: the call as it will run, and once settled what happened. */
export function approvalOf(r: PanelRequest): BlockOptionsByKind["approval"] {
	const at = r.decided_at ? ` · ${clock(r.decided_at)}` : "";
	return {
		tool: r.connection ? `${r.connection} › ${r.tool}` : r.tool,
		verb: r.verb ? (VERB[r.verb] ?? r.verb) : undefined,
		destructive: r.destructive,
		reason: "Its job sets this tool to Ask: the agent wants to call it with",
		args: Object.entries(r.arguments).map(([name, v]) => ({
			name,
			value: typeof v === "string" ? v : JSON.stringify(v),
		})),
		note: `Expires ${new Date(r.expires_at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}. Approving runs these arguments as saved.`,
		outcome:
			r.state === "approved"
				? `Approved ${r.scope === "session" ? "for this conversation" : "once"} by you${at}`
				: r.state === "denied"
					? `Denied by you${at} · nothing was sent`
					: r.state === "expired"
						? "Expired · nothing was sent · the turn stopped"
						: undefined,
	};
}

/** A request's ask id in the thread: `req-<id>`. */
export const requestTurnId = (id: string) => `req-${id}`;

/** A request as the thread's `approval` ask; `deciding` keeps it open, its buttons busy, while the answer goes to the engine. */
export function askOf(r: PanelRequest, deciding?: string): AskTurn {
	const state = r.state ?? "pending";
	return {
		id: requestTurnId(r.id),
		role: "assistant",
		kind: "ask",
		stage: "act",
		state:
			state === "pending"
				? "pending"
				: state === "expired"
					? "expired"
					: "answered",
		ask: {
			kind: "approval",
			...approvalOf(r),
			busy: state === "pending" && deciding === r.id,
		},
		value:
			state === "approved"
				? (r.scope ?? "once")
				: state === "denied"
					? "deny"
					: undefined,
	};
}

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

/** The LLM's text in the record, with the whole of it behind Show all. */
function sawRow(t: ToolCall): TraceIoRow | undefined {
	if (!t.llm_saw) return undefined;
	const part =
		t.llm_saw.length > 160 ? `${t.llm_saw.slice(0, 160)}…` : t.llm_saw;
	const kept = t.llm_chars ?? t.llm_saw.length;
	const note =
		kept > t.llm_saw.length
			? `\n\n(${t.llm_saw.length.toLocaleString()} of ${kept.toLocaleString()} characters kept)`
			: "";
	return {
		label: "the LLM saw",
		value: part,
		full: part === t.llm_saw && !note ? undefined : `${t.llm_saw}${note}`,
	};
}

/** What a step's record shows: went in, parsed, policy; came back, what the LLM saw, tokens. */
function record(t: ToolCall): TraceStep["io"] {
	if (!t.went_in) return undefined;
	const saw = sawRow(t);
	return {
		input: [
			{ label: "went in", value: t.went_in, code: true },
			{ label: "parsed", value: t.summary || "no arguments" },
			...(t.policy ? [{ label: "policy", value: t.policy }] : []),
		],
		output: [
			{ label: "came back", value: t.came_back || t.outcome },
			...(saw ? [saw] : []),
			...(t.tokens_in !== undefined
				? [
						{
							label: "tokens",
							value: `${t.tokens_in.toLocaleString()} in · ${(t.tokens_out ?? 0).toLocaleString()} out`,
						},
					]
				: []),
		],
	};
}

/** The `i`th tool call as a step row: its summary, its result, its record. */
export function traceStepOf(t: ToolCall, i: number): TraceStep {
	return {
		id: `t${i + 1}`,
		label: t.name,
		key: t.name,
		detail: t.summary ?? argsLine(t.arguments),
		result: t.result || undefined,
		state: t.outcome === "ok" ? "done" : "failed",
		error: t.outcome === "ok" ? undefined : t.outcome,
		duration: t.took_ms,
		io: record(t),
	};
}

const trace = (tools: ToolCall[]): TraceStep[] => tools.map(traceStepOf);

/** What a load step would write, as the engine previewed it. */
export interface LoadStepPreview {
	rows: number;
	created: number;
	updated: number;
	unchanged: number;
	refused: number;
}

export interface EngineStep {
	n: number;
	kind: string;
	target: Record<string, unknown>;
	args: Record<string, unknown>;
	issues: string[];
	state: ProposalStepState;
	reason: string | null;
	preview?: LoadStepPreview | null;
}

/**
 * What a load step would do, as rows: what its preview found, then each column as it maps —
 * `Rows 12`, `New 10`, `code → code`.
 */
export function loadRows(
	s: EngineStep,
): { label: string; value: string }[] | undefined {
	const p = s.preview;
	const mapping = (s.args.mapping ?? {}) as {
		columns?: Record<string, string | null>;
		source?: string | null;
		target?: string | null;
	};
	const n = (value: number) => value.toLocaleString();
	const found = p
		? [
				{ label: "Rows", value: n(p.rows) },
				{ label: "New", value: n(p.created) },
				{ label: "Updated", value: n(p.updated) },
				{ label: "Unchanged", value: n(p.unchanged) },
				{ label: "Refused", value: n(p.refused) },
			]
		: [];
	const mapped = [
		...(mapping.source ? [{ label: mapping.source, value: "→ from" }] : []),
		...(mapping.target ? [{ label: mapping.target, value: "→ to" }] : []),
		...Object.entries(mapping.columns ?? {})
			.filter(([, property]) => property)
			.map(([column, property]) => ({ label: column, value: `→ ${property}` })),
	];
	const rows = [...found, ...mapped];
	return rows.length ? rows : undefined;
}

/**
 * What a step changes: `Air.airport.iata`, `Twitter.Hashtag → Air.airport`; a
 * policy or an agent by name, `Reminders → hearing-reminder` when one is
 * attached to the other.
 */
export function stepWhat(target: Record<string, unknown>): string {
	if (target.dataset)
		return `${target.connection} · ${target.dataset} → ${target.model}.${target.type}`;
	if (target.from && target.to) return `${target.from} → ${target.to}`;
	if (target.policy && target.agent)
		return `${target.policy} → ${target.agent}`;
	if (target.policy) return String(target.policy);
	if (target.agent) return String(target.agent);
	return [target.model, target.type, target.property]
		.filter((part) => typeof part === "string" && part)
		.join(".");
}

/** A step's id in the kit: its proposal and its number, `<proposal>:<n>`. */
export const stepId = (proposal: string, n: number) => `${proposal}:${n}`;

/** What the panel knows beyond the saved turns: proposals as they stand, what is being decided, what was applied. */
export interface LiveState {
	/** Each proposal as the engine reads it now, by id; a turn's block is a snapshot of when it was made. */
	proposals: Map<
		string,
		{ summary: string; steps: EngineStep[]; proposedAt?: string }
	>;
	/** The proposal being decided, whose buttons wait. */
	busy: string | null;
	/** Why the last decision on a proposal was refused, by id. */
	errors: Map<string, string>;
	/** Filters applied to Records, as `<turn>:<block index>`. */
	applied: Set<string>;
	/** The session's tool requests by the turn they waited in, drawn after it. */
	requests?: Map<number, PanelRequest[]>;
	/** The request being decided. */
	deciding?: string;
	/** The person's LLMs whose cap would reach what the session's cap hides: an answer's Change the LLM. */
	llms?: Hidden["llms"];
	/** The models the session hides now; an answer kept from none of them any more offers Retry turn. */
	hidden?: string[];
}

/** The action id of an answer's Fork from here, beside its time: fork the board at that turn. */
export const FORK_HERE = "fork-here";

export const NO_LIVE: LiveState = {
	proposals: new Map(),
	busy: null,
	errors: new Map(),
	applied: new Set(),
};

/** The kinds that change no draft: a stitch, a publish, a load. */
const NOT_DRAFT = new Set(["stitch.declare", "model.publish", "load.run"]);

/** Where accepting lands: the drafts of the models the steps change, a stitch made active, a publish, a load, or a policy or agent saved. */
export function lands(steps: EngineStep[]): string | undefined {
	const models = [
		...new Set(
			steps
				.filter((s) => !NOT_DRAFT.has(s.kind))
				.map((s) => s.target.model)
				.filter((m): m is string => typeof m === "string"),
		),
	];
	const stitches = steps.some((s) => s.kind === "stitch.declare");
	const policies = steps.some((s) => s.kind.startsWith("policy."));
	const agents = steps.some((s) => s.kind.startsWith("agent."));
	const publishes = steps.some((s) => s.kind === "model.publish");
	const loads = steps.some((s) => s.kind === "load.run");
	const parts = [
		models.length
			? `Lands in the ${models.join(", ")} draft${models.length > 1 ? "s" : ""}; the database changes on Publish`
			: "",
		stitches ? "a stitch is active once accepted" : "",
		policies ? "accepting saves the policy as you would by hand" : "",
		agents ? "accepting saves the agent as you would by hand" : "",
		publishes ? "accepting a publish makes the draft active, as by hand" : "",
		loads
			? "an accepted load runs as you and is in Loads, where it can be undone"
			: "",
	].filter(Boolean);
	if (!parts.length) return undefined;
	const text = parts.join("; ");
	return text[0].toUpperCase() + text.slice(1);
}

function step(
	proposal: string,
	s: EngineStep,
	busy: boolean,
	proposedAt?: string,
): ProposalStep {
	return {
		waitingSince: s.state === "open" ? proposedAt : undefined,
		id: stepId(proposal, s.n),
		busy,
		kind: s.kind,
		what: stepWhat(s.target),
		note:
			s.reason ??
			(s.kind === "load.run" ? undefined : argsLine(s.args) || undefined),
		rows: s.kind === "load.run" ? loadRows(s) : undefined,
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
export function block(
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
			steps: steps.map((s) => step(id, s, live.busy === id, now?.proposedAt)),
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

/** The engine's `hidden` block as the kit's alerts: what the turn's reads could not use, named for the person. */
function hiddenAlerts(b: EngineBlock, live: LiveState): AnswerTurn["blocks"] {
	const llm = (b.llm ?? {}) as { name?: string };
	return inAnswer(
		(b.items ?? []) as HiddenFromLlm[],
		{
			llm: llm.name ?? "the LLM",
			agent: String(b.agent ?? "the agent"),
		},
		live.llms,
		live.hidden,
	).map((a) => ({ kind: "alert", ...a }));
}

export function answer(turn: PanelTurn, live: LiveState): AnswerTurn {
	const failed = turn.error;
	const blocks = turn.blocks.flatMap((b, i) => {
		if (b.kind === "hidden") return hiddenAlerts(b, live);
		const drawn = block(b, i, turn.n, live);
		return drawn ? [drawn] : [];
	});
	return {
		id: `a${turn.n}`,
		role: "assistant",
		kind: "answer",
		// A turn with a problem failed: the footer says so and how long it ran, never "Answered in".
		state: failed ? "error" : STATE[turn.state],
		trace:
			turn.state === "waiting"
				? [
						...trace(turn.tools),
						{
							id: "waiting",
							label: "approval",
							detail: "waits for your approval",
							state: "waiting",
						},
					]
				: turn.tools.length
					? trace(turn.tools)
					: undefined,
		blocks: failed
			? [{ kind: "alert", ...problemAlert(failed) }] // its tone and fix, as the spec words the code
			: turn.state === "failed" && !blocks.length
				? [
						{
							kind: "cannot",
							reason: "This turn failed before it answered.",
							remedy: "Ask again.",
						},
					]
				: blocks,
		startedAt: turn.created_at,
		report: reportOf(turn.report),
		duration: turn.state === "running" ? undefined : turn.took_ms,
	};
}

/** The chip's id in the composer: its kind and its ref. */
export const chipId = (c: ContextChip) => `${c.kind}:${c.ref}`;

/** The engine's report as the kit's: its tokens are named in and out. */
function reportOf(r: TurnOut["report"]): RunReport | undefined {
	if (!r) return undefined;
	return { ...r, tokens: { in: r.tokens.in ?? 0, out: r.tokens.out ?? 0 } };
}

/** Where a fork carries on from: the parent's last turn it reads, and the parent's board when it has one. */
export interface ForkLine {
	at: number;
	board?: { id: string; title: string };
}

/** The action id of the fork note's link: open the board the conversation was forked from. */
export const OPEN_PARENT = "open-parent";

/**
 * A fork's inherited turns, then a note where it carries on, then its own. Turns
 * whose text was cleared with their conversation are left out and counted in a
 * note of their own.
 */
function forked(
	id: string,
	turns: PanelTurn[],
	fork: ForkLine,
	draw: (t: PanelTurn) => Turn[],
): Turn[] {
	const mine = (t: PanelTurn) => !t.session_id || t.session_id === id;
	const inherited = turns.filter((t) => !mine(t));
	const kept = inherited.filter((t) => t.question);
	const cleared = inherited.length - kept.length;
	const notes: Turn[] = [
		...(cleared
			? [
					{
						id: "cleared",
						role: "note" as const,
						text: `${cleared} earlier ${cleared === 1 ? "turn" : "turns"} cleared: the conversation it carries on from was deleted`,
					},
				]
			: []),
		{
			id: "forked",
			role: "note",
			text: fork.board
				? `Forked after turn ${fork.at} from`
				: `Forked after turn ${fork.at} from another conversation`,
			action: fork.board
				? { id: OPEN_PARENT, label: fork.board.title }
				: undefined,
		},
	];
	return [...kept.flatMap(draw), ...notes, ...turns.filter(mine).flatMap(draw)];
}

/** The whole conversation for `ChatSession`; `world` is the World the page reads in. */
export function toSpec(
	id: string,
	title: string | undefined,
	turns: PanelTurn[],
	chips: ContextChip[],
	placeholder: string,
	live: LiveState = NO_LIVE,
	tools: Pick<ComposerSpec, "controls" | "readouts" | "held" | "alerts"> = {},
	fork?: ForkLine,
	world?: WorldDefinitionData,
): ConversationSpec {
	const context: ComposerContext[] = chips.map((c) => ({
		id: chipId(c),
		kind: c.kind,
		label: c.label,
	}));
	return {
		id,
		title,
		// The World it reads in: the kit draws "Reads in 🧭 …" under the header, which then doesn't name it.
		...(world ? { access: { kind: "world", label: world.name, world } } : {}),
		composer: {
			placeholder,
			label: "Ask the assistant",
			context,
			...tools,
		},
		turns: fork
			? forked(id, turns, fork, (t) => exchange(t, live))
			: turns.flatMap((t) => exchange(t, live)),
	};
}

/** Why an answer may be incomplete: the turn ended at its limit; nothing when it answered on its own. */
export function limitNote(
	limit: TurnOut["limit"] | undefined,
	at: number | null | undefined,
): string | undefined {
	if (!limit || at == null) return undefined;
	const what =
		limit === "steps"
			? `${at.toLocaleString()} ${at === 1 ? "tool call" : "tool calls"}`
			: `${at.toLocaleString()} tokens`;
	return `Ended at its limit of ${what}, so this answer may be incomplete.`;
}

/** One turn as the thread draws it: the person's question, the answer, and a note when it ended at its limit. */
export function exchange(t: PanelTurn, live: LiveState = NO_LIVE): Turn[] {
	const limited = limitNote(t.limit, t.limit_at);
	return [
		{
			id: `q${t.n}`,
			role: "analyst",
			text: t.question,
			context: t.context.length ? t.context.map((c) => c.label) : undefined,
			at: t.created_at,
		},
		answer(t, live),
		...(live.requests?.get(t.n) ?? []).map((r) => askOf(r, live.deciding)),
		...(limited
			? [{ id: `limit${t.n}`, role: "note" as const, text: limited }]
			: []),
	];
}

/** Each request by the turn it waited in (`turn_n`), oldest first; the engine lists them newest first. */
export function requestsByTurn(
	requests: PanelRequest[],
): Map<number, PanelRequest[]> {
	const by = new Map<number, PanelRequest[]>();
	for (const r of [...requests].reverse())
		if (r.turn_n !== undefined)
			by.set(r.turn_n, [...(by.get(r.turn_n) ?? []), r]);
	return by;
}
