/**
 * Every problem the engine can answer, as Studio shows it: its tone and its fix, by the engine's `code` (and the
 * `side` of an access refusal), as `specs/core/studio/exceptions.md` lists them. This is the one place a code is
 * worded; a page shows `problemAlert(problem)` where the person works and answers the fix's action id.
 *
 *     const alert = problemAlert({ code: "assistant.no_llm", detail: "No LLM is picked…" });
 *     <AlertBlock spec={alert} onAction={(_, id) => fix(String(id))} />
 *
 * The title is the engine's `detail`, so the names in it (policies, connections, types) are the engine's and Studio
 * adds none. A code no row names is the generic error: the detail and the `request_id`, for support.
 */
import type { AlertOptions } from "@invana/blocks";

/** A fix a page answers: where it goes or what it does. */
export type Fix =
	| "attach-cap"
	| "attach-job"
	| "change-llm"
	| "choose-agent"
	| "discard-draft"
	| "map-again"
	| "map-column"
	| "open-connection"
	| "open-file"
	| "open-policy"
	| "open-settings"
	| "pick-llm"
	| "pick-storage"
	| "retry"
	| "sign-in"
	| "stop"
	| "switch-on";

type Tone = NonNullable<AlertOptions["tone"]>;

interface Row {
	tone: Tone;
	/** The fixes, the first the governed one; their labels, as the spec words them. */
	fix?: [Fix, string][];
}

const RETRY: [Fix, string] = ["retry", "Retry"];
const SWITCH_ON: [Fix, string] = ["switch-on", "Switch it on"];
const OPEN_CONNECTION: [Fix, string] = ["open-connection", "Open connection"];
const OPEN_POLICY: [Fix, string] = ["open-policy", "Open policy"];
const CHANGE_LLM: [Fix, string] = ["change-llm", "Change the LLM"];
const MAP_COLUMN: [Fix, string] = ["map-column", "Map a column"];

/** Each code's tone and fix, as the spec's tables give them. */
const ROWS: Record<string, Row> = {
	// Every product
	"access.tool_denied": { tone: "error", fix: [OPEN_POLICY] },
	"access.tool_ask": { tone: "info" },
	"access.request_denied": { tone: "warning" },
	"access.request_expired": { tone: "warning" },
	"access.no_cap": {
		tone: "error",
		fix: [["attach-cap", "Attach a cap"], OPEN_CONNECTION],
	},
	"access.no_job": { tone: "error", fix: [["attach-job", "Attach a job"]] },
	"agent.no_job": { tone: "error", fix: [["attach-job", "Attach a job"]] },
	"access.field": { tone: "warning", fix: [OPEN_POLICY] },
	"access.leak": { tone: "error", fix: [OPEN_POLICY] },
	"access.path": { tone: "error", fix: [OPEN_POLICY] },
	"auth.reauth_required": { tone: "info", fix: [["sign-in", "Sign in"]] },
	"assistant.no_llm": { tone: "error", fix: [["pick-llm", "Pick an LLM"]] },
	"assistant.llm_no_tools": { tone: "error", fix: [CHANGE_LLM] },
	"agent.llm_no_tools": { tone: "error", fix: [CHANGE_LLM] },
	source_unavailable: { tone: "error", fix: [RETRY, OPEN_CONNECTION] },
	source_refused: { tone: "error", fix: [OPEN_CONNECTION] },
	"access.log_unavailable": { tone: "error", fix: [RETRY] },
	not_ready: { tone: "info" },
	"assistant.busy": { tone: "warning", fix: [["stop", "Stop"]] },
	"assistant.stopped": { tone: "error", fix: [RETRY] },
	"assistant.board_conversation": { tone: "info" },
	"board.fork_turn": { tone: "error" },
	permission_denied: { tone: "error", fix: [SWITCH_ON] },
	// Model
	"version.invalid": { tone: "error" },
	"publish.precheck_failed": { tone: "error" },
	"publish.change_failed": { tone: "error", fix: [RETRY, OPEN_CONNECTION] },
	"version.nothing_staged": {
		tone: "info",
		fix: [["discard-draft", "Discard the draft"]],
	},
	"proposal.stale": { tone: "warning" },
	"load.mapping_invalid": { tone: "error", fix: [MAP_COLUMN] },
	"load.no_key_column": { tone: "error", fix: [MAP_COLUMN] },
	"load.version_changed": {
		tone: "warning",
		fix: [["map-again", "Map again"]],
	},
	"load.busy": { tone: "warning" },
	"load.too_large": { tone: "error" },
	"load.unreadable": { tone: "error" },
	"storage.not_set": { tone: "error", fix: [["pick-storage", "Pick storage"]] },
	// Explore
	"plan.invalid": { tone: "error" },
	"plan.timeout": { tone: "warning", fix: [RETRY] },
	"board.invalid": { tone: "error" },
	"world.invalid": { tone: "error" },
	// Access
	"policy.in_use": { tone: "error" },
	"policy.invalid": { tone: "error" },
	"access.self": { tone: "error" },
	// Agents
	"agent.not_running": { tone: "info" },
	"mcp.rate_limited": { tone: "warning", fix: [RETRY] },
	"mcp.no_agent": {
		tone: "error",
		fix: [["choose-agent", "Choose its agent"]],
	},
	"files.changed_since": {
		tone: "warning",
		fix: [["open-file", "Open the file"]],
	},
};

/** What a page passes: the engine's problem, as its body or a streamed error carries it. */
export interface ProblemLike {
	code: string;
	detail: string;
	request_id?: string;
	side?: string;
	/** The policy that refused it, when an access refusal names one: what Open policy opens. */
	policy_id?: string;
	/** The connection a switch or a cap is on, when the refusal names one: what Switch it on and Attach a cap act on. */
	connection_id?: string | null;
	/** Which of the connection's tabs holds the switch (`tools`, `llms`), and the switch, to mark. */
	tab?: string | null;
	switch?: string | null;
}

/** Whether the spec names `code`, so it shows its own words and fix rather than the generic error. */
export function isKnown(code: string): boolean {
	return code in ROWS;
}

/** The row of a problem's code; a tool denied by a switch in Settings (side `settings`) is fixed by the switch. */
function rowOf(problem: ProblemLike): Row | undefined {
	if (problem.code === "access.tool_denied" && problem.side === "settings")
		return { tone: "error", fix: [SWITCH_ON] };
	return ROWS[problem.code];
}

/** Whether the engine named what a fix acts on: a policy to open, a connection to switch on or to cap. */
function named(id: Fix, problem: ProblemLike): boolean {
	if (id === "open-policy") return !!problem.policy_id;
	if (id === "switch-on" || id === "attach-cap") return !!problem.connection_id;
	return true;
}

/**
 * The action id a fix is sent with: a fix that acts on something carries it, so the page needs no lookup.
 * `switch-on:<connection>/<tab>[/<switch>]` opens the connection's tab with the switch marked;
 * `attach-cap:<connection>` writes Invana's step that caps it.
 */
function acting(id: Fix, problem: ProblemLike): string {
	if (id === "attach-cap") return `${id}:${problem.connection_id}`;
	if (id !== "switch-on") return id;
	const at = [problem.connection_id, problem.tab ?? "tools", problem.switch];
	return `${id}:${at.filter(Boolean).join("/")}`;
}

/** The problem as the kit's `alert`: the engine's words, the row's tone and fixes, the code small. */
export function problemAlert(problem: ProblemLike): AlertOptions {
	const row = rowOf(problem);
	if (!row)
		return {
			tone: "error",
			title: problem.detail || "Something went wrong.",
			code: problem.request_id
				? `reference ${problem.request_id}`
				: problem.code,
		};
	return {
		tone: row.tone,
		title: problem.detail,
		actions: row.fix
			?.filter(([id]) => named(id, problem))
			.map(([id, label]) => ({ id: acting(id, problem), label })),
		code: [
			problem.side ? `${problem.code} · ${problem.side}` : problem.code,
			problem.request_id && `reference ${problem.request_id}`,
		]
			.filter(Boolean)
			.join(" · "),
	};
}
