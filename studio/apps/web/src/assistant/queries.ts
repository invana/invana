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
 *     for await (const event of askTurn(graph, sessionId, { question, context }, signal)) {
 *       // { event: "step" | "block" | "done" | "error", data }
 *     }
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
export type AssistantLlm = S["AssistantLlm"];
export type SessionOut = S["SessionOut"];
export type SessionDetail = S["SessionDetail"];
export type TurnOut = S["TurnOut"];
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

/** One event of a streamed turn, as the engine names it. */
export type TurnEvent =
	| { event: "step"; data: ToolCall }
	| { event: "block"; data: EngineBlock }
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

/** One block of an answer, as the engine writes it: `text`, `proposal` or `filters`. */
export type EngineBlock = { kind: string } & Record<string, unknown>;

/** The end of a turn: its number, state, blocks, tool calls, tokens and time. */
export interface TurnDone {
	n: number;
	state: "answered" | "stopped";
	blocks: EngineBlock[];
	tools: ToolCall[];
	tokens_in: number;
	tokens_out: number;
	took_ms: number;
}

async function unwrap<T>(
	call: Promise<{ data?: T; error?: unknown }>,
): Promise<T> {
	const { data, error } = await call;
	if (error !== undefined) throw error;
	return data as T;
}

export const assistantKeys = {
	all: (graph: string) => ["graphs", graph, "assistant"] as const,
	llms: (graph: string) => ["graphs", graph, "assistant", "llms"] as const,
	sessions: (graph: string) =>
		["graphs", graph, "assistant", "sessions"] as const,
	session: (graph: string, id: string) =>
		["graphs", graph, "assistant", "sessions", id] as const,
	proposal: (graph: string, id: string) =>
		["graphs", graph, "assistant", "proposals", id] as const,
};

const llmsQuery = (graph: string) => ({
	queryKey: assistantKeys.llms(graph),
	queryFn: () =>
		unwrap(
			api.GET("/api/graphs/{graph}/assistant/llms", {
				params: { path: { graph } },
			}),
		),
});

/** The LLMs the person may pick: in use, each saying whether it takes tools. */
export function useAssistantLlms(graph: string, enabled = true) {
	return useQuery({ ...llmsQuery(graph), enabled });
}

/** The same list, read now if it is not loaded yet — a question asked before the picker filled. */
export function useEnsureAssistantLlms(graph: string) {
	const queries = useQueryClient();
	return () => queries.ensureQueryData(llmsQuery(graph));
}

/** The person's sessions in the Graph, newest first. */
export function useAssistantSessions(graph: string, enabled = true) {
	return useQuery({
		queryKey: assistantKeys.sessions(graph),
		enabled,
		queryFn: () =>
			unwrap(
				api.GET("/api/graphs/{graph}/assistant/sessions", {
					params: { path: { graph } },
				}),
			),
	});
}

/** One of the person's sessions, with its turns. */
export function useAssistantSession(
	graph: string,
	id: string | null,
	/** Read it again this often (ms) while a turn runs. */
	refetchMs: number | false = false,
) {
	return useQuery({
		queryKey: assistantKeys.session(graph, id ?? ""),
		enabled: id !== null,
		refetchInterval: refetchMs,
		queryFn: () => readSession(graph, id ?? ""),
	});
}

/** One of the person's sessions with its turns, as `useAssistantSession` reads it. */
export function readSession(graph: string, id: string) {
	return unwrap(
		api.GET("/api/graphs/{graph}/assistant/sessions/{session_id}", {
			params: { path: { graph, session_id: id } },
		}),
	);
}

/** Start a session with the LLM picked, or the assistant default when none is. */
export function useStartSession(graph: string) {
	const queryClient = useQueryClient();
	return useMutation({
		mutationFn: (pick: { connection_id: string; llm: string } | null) =>
			unwrap(
				api.POST("/api/graphs/{graph}/assistant/sessions", {
					params: { path: { graph } },
					body: pick ?? {},
				}),
			),
		onSuccess: () =>
			queryClient.invalidateQueries({
				queryKey: assistantKeys.sessions(graph),
			}),
	});
}

/** Stop a running turn; it ends before its next step. */
export function stopTurn(graph: string, sessionId: string, n: number) {
	return unwrap(
		api.POST(
			"/api/graphs/{graph}/assistant/sessions/{session_id}/turns/{n}/stop",
			{
				params: { path: { graph, session_id: sessionId, n } },
			},
		),
	);
}

/** Ask a question; yields the turn's events as they arrive. */
export async function* askTurn(
	graph: string,
	sessionId: string,
	body: TurnIn,
	signal: AbortSignal,
): AsyncGenerator<TurnEvent> {
	const { response, error } = await api.POST(
		"/api/graphs/{graph}/assistant/sessions/{session_id}/turns",
		{
			params: { path: { graph, session_id: sessionId } },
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

// ── proposals ───────────────────────────────────────────────────────────────

/** Each proposal as it stands now; a proposal block in a turn is a snapshot of when it was made. */
export function useProposals(graph: string, ids: string[]) {
	return useQueries({
		queries: ids.map((id) => ({
			queryKey: assistantKeys.proposal(graph, id),
			queryFn: () =>
				unwrap(
					api.GET("/api/graphs/{graph}/assistant/proposals/{proposal_id}", {
						params: { path: { graph, proposal_id: id } },
					}),
				),
		})),
	});
}

/** One decision on a proposal: a step accepted or rejected, or every open step accepted. */
export type Decision =
	| { proposal: string; action: "accept" | "reject"; n: number }
	| { proposal: string; action: "accept-all" };

function decide(graph: string, d: Decision) {
	const at = { graph, proposal_id: d.proposal };
	if (d.action === "accept-all")
		return unwrap(
			api.POST("/api/graphs/{graph}/assistant/proposals/{proposal_id}/accept", {
				params: { path: at },
			}),
		);
	const path = { ...at, n: d.n };
	return unwrap(
		d.action === "accept"
			? api.POST(
					"/api/graphs/{graph}/assistant/proposals/{proposal_id}/steps/{n}/accept",
					{ params: { path } },
				)
			: api.POST(
					"/api/graphs/{graph}/assistant/proposals/{proposal_id}/steps/{n}/reject",
					{ params: { path } },
				),
	);
}

/**
 * Accept or reject through the engine, as the person. The proposal comes back
 * whole; a refused or stale step is saved by the engine, so the proposal is
 * read again either way, and an accept marks the models, drafts, versions,
 * stitches and the global model stale.
 */
export function useDecide(graph: string) {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: (d: Decision) => decide(graph, d),
		onSuccess: (data, d) =>
			queries.setQueryData(assistantKeys.proposal(graph, d.proposal), data),
		onSettled: (_data, _error, d) => {
			void queries.invalidateQueries({
				queryKey: assistantKeys.proposal(graph, d.proposal),
			});
			if (d.action === "reject") return;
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
