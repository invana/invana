/**
 * The assistant through the engine: the LLMs a session may pick, the person's
 * sessions, one session with its turns, and a turn read as it streams.
 *
 * A turn is `POST …/turns` answered as server-sent events, so it is read with
 * `fetch` and a stream reader (an `EventSource` cannot POST); it goes through
 * the api-client, so it carries the session's token and refreshes it once on
 * a 401. What is refused before the stream starts (busy, no LLM) throws the
 * engine's problem body, as every other call here does.
 *
 *     for await (const event of askTurn(sessionId, { question, context }, signal)) {
 *       // { event: "step" | "block" | "request" | "done" | "error", data }
 *     }
 *
 * A tool its job sets to **Ask** ends the stream with a `request` and `done` (`waiting`); deciding it answers
 * the same turn's stream as it carries on:
 *
 *     for await (const event of decideRequest(requestId, "once", signal)) { … }   // "session" · "deny"
 */
import type { components } from "@invana-studio/api-client";
import {
	useMutation,
	useQueries,
	useQuery,
	useQueryClient,
} from "@tanstack/react-query";
import { api } from "@/app/session";
import { modelKeys } from "@/model/queries";

type S = components["schemas"];
export type SessionOut = S["SessionOut"];
export type SessionDetail = S["SessionDetail"];
export type TurnOut = S["TurnOut"];
/** A model or type the conversation's agent's job or its LLM's cap keeps from the LLM, as the engine reads it. */
export type HiddenFromLlm = S["HiddenFromLlm"];
/** What a policy keeps from the LLM, whether that is every model, and the LLMs whose cap would reach it. */
export type Hidden = S["Hidden"];
export type Readiness = S["Readiness"];
/** One converse of a turn: the LLM thinking, from `started_ms` for `took_ms`, before it asked for `tool_calls` calls. */
export interface Round {
	round: number;
	started_ms: number;
	took_ms: number;
	tokens_in: number;
	tokens_out: number;
	tool_calls: number;
}
export type TurnIn = S["TurnIn"];
export type ProposalOut = S["ProposalOut"];
/** A tool request as the person's list reads it, its arguments with stand-ins swapped back. */
export type RequestOut = S["RequestOut"];

/** One event of a streamed turn, as the engine names it. */
export type TurnEvent =
	| { event: "step"; data: ToolCall }
	| { event: "block"; data: EngineBlock }
	| { event: "request"; data: ToolRequest }
	| { event: "done"; data: TurnDone }
	| { event: "error"; data: { code: string; detail: string } };

/**
 * A tool the LLM called, as the engine kept it: its name, arguments, `ok` or the
 * error's code and its time; the words for its row (`summary`, `result`); and what
 * went in, how it was read, the policy it ran under, what came back and what the
 * LLM saw (`llm_chars` is the whole, `llm_saw` what is kept), with the tokens of
 * the converse that asked for it. Turns saved before these were kept lack them.
 */
export interface ToolCall {
	name: string;
	arguments: Record<string, unknown>;
	outcome: string;
	took_ms: number;
	/** Since the conversation's first turn began; turns saved before it was kept lack it. */
	started_ms?: number;
	/** The LLM converse that asked for it; the turn's `rounds` has that converse's time. */
	round?: number;
	summary?: string;
	result?: string;
	writes?: boolean;
	rows?: number;
	connection?: string | null;
	went_in?: string;
	policy?: string;
	came_back?: string;
	llm_saw?: string;
	llm_chars?: number;
	tokens_in?: number;
	tokens_out?: number;
}

/**
 * A call its job sets to **Ask**, as the turn's `request` event carries it: the tool, its server (none for
 * Invana's own), its verb and `destructive` mark, the arguments with stand-ins swapped back, when it expires.
 */
export interface ToolRequest {
	id: string;
	tool: string;
	connection: string | null;
	verb?: string;
	destructive?: boolean;
	arguments: Record<string, unknown>;
	expires_at: string;
}

/** The person's answer to a request: **Approve once**, **Approve for this conversation**, or **Deny**. */
export type Reply = "once" | "session" | "deny";

/** One block of an answer, as the engine writes it: `text`, `proposal` or `filters`. */
export type EngineBlock = { kind: string } & Record<string, unknown>;

/** The end of a turn: its number, state, blocks, tool calls, tokens and time. */
export interface TurnDone {
	n: number;
	state: "answered" | "stopped" | "waiting";
	blocks: EngineBlock[];
	tools: ToolCall[];
	tokens_in: number;
	tokens_out: number;
	took_ms: number;
	limit: "steps" | "tokens" | null;
	limit_at: number | null;
}

async function unwrap<T>(
	call: Promise<{ data?: T; error?: unknown }>,
): Promise<T> {
	const { data, error } = await call;
	if (error !== undefined) throw error;
	return data as T;
}

export const assistantKeys = {
	all: ["assistant"] as const,
	sessions: (agent: string, graph: string | undefined, ownAgents: boolean) =>
		["assistant", "sessions", agent, graph ?? "", ownAgents] as const,
	session: (id: string) => ["assistant", "session", id] as const,
	proposal: (id: string) => ["assistant", "proposals", id] as const,
	requests: ["assistant", "requests"] as const,
	hidden: (agent: string, graph: string) =>
		["assistant", "hidden", agent, graph] as const,
	ready: (agent: string) => ["assistant", "ready", agent] as const,
	/** Every agent's readiness, as a prefix to read all of them again. */
	readiness: ["assistant", "ready"] as const,
	fixes: (session: string) => ["assistant", "fixes", session] as const,
};

/**
 * The person's sessions with one agent, newest first: in the Graph for Explore and Model, on none for the others.
 * `ownAgents` adds their conversations with their own agents (not a built-in), as the Agents built-in's History lists.
 */
export function useAssistantSessions(
	agent: string | undefined,
	graph: string | undefined,
	enabled = true,
	ownAgents = false,
) {
	return useQuery({
		queryKey: assistantKeys.sessions(agent ?? "", graph, ownAgents),
		enabled: enabled && !!agent,
		queryFn: () =>
			unwrap(
				api.GET("/api/assistant/sessions", {
					params: {
						query: { agent, own_agents: ownAgents, graph, limit: 200 },
					},
				}),
			),
		select: (page) => page.sessions,
	});
}

/** One of the person's sessions, with its turns. */
export function useAssistantSession(
	id: string | null,
	/** Read it again this often (ms) while a turn runs. */
	refetchMs: number | false = false,
) {
	return useQuery({
		queryKey: assistantKeys.session(id ?? ""),
		enabled: id !== null,
		refetchInterval: refetchMs,
		queryFn: () => readSession(id ?? ""),
	});
}

/**
 * What a new conversation with `agent` in `graph` would have hidden from its LLM, before the first question; a
 * session reads it as its own `hidden`.
 */
export function useHiddenBefore(
	agent: string | undefined,
	graph: string | undefined,
	enabled: boolean,
) {
	return useQuery({
		queryKey: assistantKeys.hidden(agent ?? "", graph ?? ""),
		enabled: enabled && !!agent && !!graph,
		queryFn: () =>
			unwrap(
				api.GET("/api/assistant/hidden", {
					params: { query: { agent: agent ?? "", graph: graph ?? "" } },
				}),
			),
	});
}

/**
 * What would refuse a question to `agent` before it is asked (no LLM, an LLM that takes no tools, no job, no cap),
 * as the engine words it; read again whenever the person comes back from fixing it.
 */
export function useReadiness(agent: string | undefined) {
	return useQuery({
		queryKey: assistantKeys.ready(agent ?? ""),
		enabled: !!agent,
		queryFn: () =>
			unwrap(
				api.GET("/api/assistant/ready", {
					params: { query: { agent: agent ?? "" } },
				}),
			),
	});
}

/** One of the person's sessions with its turns, as `useAssistantSession` reads it. */
export function readSession(id: string) {
	return unwrap(
		api.GET("/api/assistant/sessions/{session_id}", {
			params: { path: { session_id: id } },
		}),
	);
}

/** Start a session run by an agent, on its LLM: in the Graph for Explore and Model, on none for the others. */
export function useStartSession() {
	const queryClient = useQueryClient();
	return useMutation({
		mutationFn: ({ agent, graph }: { agent: string; graph?: string }) =>
			unwrap(
				api.POST("/api/assistant/sessions", {
					body: { agent_id: agent, graph: graph ?? null },
				}),
			),
		onSuccess: () =>
			queryClient.invalidateQueries({
				queryKey: ["assistant", "sessions"],
			}),
	});
}

/** Stop a run's (a session's) running turn; it ends before its next step. */
export function stopRun(sessionId: string) {
	return unwrap(
		api.POST("/api/agents/runs/{run_id}/stop", {
			params: { path: { run_id: sessionId } },
		}),
	);
}

/** Ask a question; yields the turn's events as they arrive. */
export async function* askTurn(
	sessionId: string,
	body: TurnIn,
	signal: AbortSignal,
): AsyncGenerator<TurnEvent> {
	const { response, error } = await api.POST(
		"/api/assistant/sessions/{session_id}/turns",
		{
			params: { path: { session_id: sessionId } },
			body,
			parseAs: "stream",
			signal,
		},
	);
	if (error !== undefined) throw error;
	yield* turnEvents(response);
}

/** A turn's events off its response, as they arrive: an assistant turn's and an agent's run alike. */
export async function* turnEvents(
	response: Response,
): AsyncGenerator<TurnEvent> {
	if (!response.body) return;
	const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
	let buffer = "";
	for (;;) {
		const { value, done } = await reader.read();
		if (done) break;
		buffer += value;
		let end = buffer.indexOf("\n\n");
		while (end >= 0) {
			const event = parse(buffer.slice(0, end));
			buffer = buffer.slice(end + 2);
			if (event) yield event;
			end = buffer.indexOf("\n\n");
		}
	}
}

/** One `event: …` / `data: …` frame. */
function parse(frame: string): TurnEvent | undefined {
	let name = "";
	let data = "";
	for (const line of frame.split("\n")) {
		if (line.startsWith("event: ")) name = line.slice(7);
		else if (line.startsWith("data: ")) data += line.slice(6);
	}
	if (!name || !data) return undefined;
	return { event: name, data: JSON.parse(data) } as TurnEvent;
}

// ── tool requests ───────────────────────────────────────────────────────────

/** The person's tool requests, newest first: pending, approved, denied and expired. */
export function useRequests() {
	return useQuery({
		queryKey: assistantKeys.requests,
		queryFn: () => unwrap(api.GET("/api/assistant/requests")),
	});
}

/** Approve (once, or for this conversation) or deny a request; yields its turn's events as it carries on. */
export async function* decideRequest(
	id: string,
	reply: Reply,
	signal: AbortSignal,
): AsyncGenerator<TurnEvent> {
	const path = { params: { path: { request_id: id } } };
	const { response, error } =
		reply === "deny"
			? await api.POST("/api/assistant/requests/{request_id}/deny", {
					...path,
					parseAs: "stream",
					signal,
				})
			: await api.POST("/api/assistant/requests/{request_id}/approve", {
					...path,
					body: { scope: reply },
					parseAs: "stream",
					signal,
				});
	if (error !== undefined) throw error;
	yield* turnEvents(response);
}

// ── proposals ───────────────────────────────────────────────────────────────

/** The session's Fixes with an open step: Invana's proposals, each adding one hidden model to the policy hiding it. */
export function useFixes(session: string | null) {
	return useQuery({
		queryKey: assistantKeys.fixes(session ?? ""),
		enabled: session !== null,
		queryFn: () =>
			unwrap(
				api.GET("/api/assistant/sessions/{session_id}/fixes", {
					params: { path: { session_id: session ?? "" } },
				}),
			),
	});
}

/** Write the Fix of an LLM with no cap: Invana's step attaching Metadata only; nothing is attached until accepted. */
export function useCapFix() {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: ({
			session,
			connection,
		}: {
			session: string;
			connection: string;
		}) =>
			unwrap(
				api.POST("/api/assistant/sessions/{session_id}/cap/fix", {
					params: { path: { session_id: session } },
					body: { connection_id: connection },
				}),
			),
		onSettled: (_data, _error, { session }) =>
			queries.invalidateQueries({ queryKey: assistantKeys.fixes(session) }),
	});
}

/** Write the Fix of a hidden model: Invana's step, no LLM asked; nothing changes until it is accepted. */
export function useFix() {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: ({ session, model }: { session: string; model: string }) =>
			unwrap(
				api.POST("/api/assistant/sessions/{session_id}/hidden/fix", {
					params: { path: { session_id: session } },
					body: { model },
				}),
			),
		onSettled: (_data, _error, { session }) =>
			queries.invalidateQueries({ queryKey: assistantKeys.fixes(session) }),
	});
}

/** Each proposal as it stands now; a proposal block in a turn is a snapshot of when it was made. */
export function useProposals(ids: string[]) {
	return useQueries({
		queries: ids.map((id) => ({
			queryKey: assistantKeys.proposal(id),
			queryFn: () =>
				unwrap(
					api.GET("/api/assistant/proposals/{proposal_id}", {
						params: { path: { proposal_id: id } },
					}),
				),
		})),
	});
}

/** One decision on a proposal: a step accepted or rejected, or every open step accepted. */
export type Decision =
	| { proposal: string; action: "accept" | "reject"; n: number }
	| { proposal: string; action: "accept-all" };

function decide(d: Decision) {
	const at = { proposal_id: d.proposal };
	if (d.action === "accept-all")
		return unwrap(
			api.POST("/api/assistant/proposals/{proposal_id}/accept", {
				params: { path: at },
			}),
		);
	const path = { ...at, n: d.n };
	return unwrap(
		d.action === "accept"
			? api.POST("/api/assistant/proposals/{proposal_id}/steps/{n}/accept", {
					params: { path },
				})
			: api.POST("/api/assistant/proposals/{proposal_id}/steps/{n}/reject", {
					params: { path },
				}),
	);
}

/**
 * Accept or reject through the engine, as the person. The proposal comes back
 * whole; a refused or stale step is saved by the engine, so the proposal is
 * read again either way. An accept in a Graph marks its models, drafts,
 * versions, stitches and the global model stale; the caller marks what a
 * policy or agent step changes.
 */
export function useDecide(graph: string | undefined) {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: (d: Decision) => decide(d),
		onSuccess: (data, d) =>
			queries.setQueryData(assistantKeys.proposal(d.proposal), data),
		onSettled: (_data, _error, d) => {
			void queries.invalidateQueries({
				queryKey: assistantKeys.proposal(d.proposal),
			});
			if (d.action === "reject" || !graph) return;
			for (const key of [
				modelKeys.models(graph),
				modelKeys.global(graph),
				modelKeys.stitches(graph),
				modelKeys.graphs,
			])
				void queries.invalidateQueries({ queryKey: key });
		},
	});
}
