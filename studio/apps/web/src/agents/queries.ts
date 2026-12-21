/**
 * The person's agents, the LLMs they may run on, their runs, and the policy calls the agent pages make.
 *
 * | Hook | Reads or writes |
 * |---|---|
 * | `useAgents` · `useAgent` | `GET /api/agents?since=` (the built-ins first, in product order; `runs_since` from the start of today) · one |
 * | `useAgentCounts` | `GET /api/agents/counts`: how many agents are built in and the person's own |
 * | `useSkills` | `GET /api/agents/skills`: every skill, its tools (each with its verb) and the proposal kinds it may write |
 * | `useRunsToday` | `GET /api/agents/runs?since=`: the runs since the start of today, the engine's count |
 * | `useDestinations` | `GET /api/agents/{id}/destinations`: every place it sends, its cap, since when, what it gets |
 * | `useLlmChoices` | `GET /api/agents/llms`, or with an agent, what it would get at each (`/{id}/llms`) |
 * | `useCreateAgent` · `useSaveAgent` · `useDeleteAgent` | `POST` · `PUT` · `DELETE /api/agents` |
 * | `useRuns` · `useRun` | `GET /api/agents/runs` (filtered and paged by the engine) · one with its turns and steps |
 * | `useFits` · `useAttachJob` | `POST /api/policies/fit` · `POST /api/policies/{id}/attachments` (a fresh sign-in) |
 * | `runAgent` | `POST /api/agents/{id}/run`: the run's events as they arrive; the run lasts as long as its stream |
 * | `useCheck` · `usePolicy` · `readStepEvent` | `GET /api/policies/check` · one policy · what one step sent (a fresh sign-in) |
 * | `setToolMode` | `POST /api/policies/{id}/tools`: a refused step's fix, the tool's mode in its job (a fresh sign-in) |
 *
 * Every figure is the engine's; the pages only format it.
 */

import { type components, problemMessage } from "@invana-studio/api-client";
import {
	keepPreviousData,
	useMutation,
	useQuery,
	useQueryClient,
} from "@tanstack/react-query";
import { api, connection } from "@/app/session";
import type { TurnEvent } from "@/assistant/queries";
import { turnEvents } from "@/assistant/stream";

export type Agent = components["schemas"]["AgentOut"];
export type AgentCounts = components["schemas"]["AgentCounts"];
export type Skill = components["schemas"]["SkillOut"];
export type AgentIn = components["schemas"]["AgentIn"];
export type LlmChoice = components["schemas"]["LlmChoice"];
export type Run = components["schemas"]["RunOut"];
export type RunPage = components["schemas"]["RunPage"];
export type RunDetail =
	components["schemas"]["invana__backend__ai__agents__RunDetail"];
export type RunStep = RunDetail["run_steps"][number];
export type Fit = components["schemas"]["Fit"];
export type Destination = components["schemas"]["AgentDestination"];
export type Check = components["schemas"]["CheckOut"];
export type Policy = components["schemas"]["PolicyOut"];
export type StepEvent = components["schemas"]["EventDetail"];

export const RUNS_PAGE = 25;

export interface RunFilters {
	agent: string;
	status:
		| ""
		| "running"
		| "waiting"
		| "answered"
		| "stopped"
		| "failed"
		| "refused";
	source: "" | "run_it" | "conversation";
	/** Only the runs since the start of today. */
	today: boolean;
	page: number;
}

/** The start of the person's today, as the engine's `since`: the window opens here, the engine counts. */
export function startOfToday(): string {
	const at = new Date();
	at.setHours(0, 0, 0, 0);
	return at.toISOString();
}

export const agentKeys = {
	all: ["agents"] as const,
	list: (since: string) => ["agents", "list", since] as const,
	counts: ["agents", "counts"] as const,
	today: (since: string) => ["agents", "runs", "today", since] as const,
	destinations: (id: string) => ["agents", id, "destinations"] as const,
	one: (id: string) => ["agents", id] as const,
	llms: (agent?: string) => ["agents", "llms", agent ?? ""] as const,
	skills: ["agents", "skills"] as const,
	runs: (f: RunFilters) => ["agents", "runs", f] as const,
	run: (id: string) => ["agents", "run", id] as const,
	fits: (agent: string) => ["agents", "fits", agent] as const,
	check: (agent: string, destination: string, graph: string) =>
		["agents", "check", agent, destination, graph] as const,
};

/** The engine's problem, or its message; a fresh sign-in reads `auth.reauth_required`. */
export class ProblemError extends Error {
	constructor(readonly problem: unknown) {
		super(problemMessage(problem));
	}
	get code(): string | undefined {
		const p = this.problem;
		return typeof p === "object" && p !== null && "code" in p
			? String(p.code)
			: undefined;
	}
}

function fail(error: unknown): never {
	throw new ProblemError(error);
}

export function useAgents() {
	const since = startOfToday();
	return useQuery<Agent[]>({
		queryKey: agentKeys.list(since),
		queryFn: async ({ signal }) => {
			const { data, error } = await api.GET("/api/agents", {
				params: { query: { since } },
				signal,
			});
			return data ?? fail(error);
		},
	});
}

/** How many of the person's agents are built in and how many are their own, counted by the engine. */
export function useAgentCounts() {
	return useQuery<AgentCounts>({
		queryKey: agentKeys.counts,
		queryFn: async ({ signal }) => {
			const { data, error } = await api.GET("/api/agents/counts", { signal });
			return data ?? fail(error);
		},
	});
}

/** Every skill an agent may hold, with its tools and the proposal kinds it may write. */
export function useSkills() {
	return useQuery<Skill[]>({
		queryKey: agentKeys.skills,
		staleTime: Number.POSITIVE_INFINITY,
		queryFn: async ({ signal }) => {
			const { data, error } = await api.GET("/api/agents/skills", { signal });
			return data ?? fail(error);
		},
	});
}

/** How many runs started since the start of today, counted by the engine. */
export function useRunsToday() {
	const since = startOfToday();
	return useQuery<number>({
		queryKey: agentKeys.today(since),
		queryFn: async ({ signal }) => {
			const { data, error } = await api.GET("/api/agents/runs", {
				params: { query: { since, limit: 1 } },
				signal,
			});
			return data ? data.total : fail(error);
		},
	});
}

/** Every place the agent sends, in order (its LLM, its fallback, its MCP servers), with its cap and what it gets. */
export function useDestinations(agent: string) {
	return useQuery<Destination[]>({
		queryKey: agentKeys.destinations(agent),
		queryFn: async ({ signal }) => {
			const { data, error } = await api.GET(
				"/api/agents/{agent_id}/destinations",
				{ params: { path: { agent_id: agent } }, signal },
			);
			return data ?? fail(error);
		},
	});
}

export function useAgent(id: string) {
	return useQuery<Agent>({
		queryKey: agentKeys.one(id),
		queryFn: async ({ signal }) => {
			const { data, error } = await api.GET("/api/agents/{agent_id}", {
				params: { path: { agent_id: id } },
				signal,
			});
			return data ?? fail(error);
		},
	});
}

/** Every LLM the person may pick, with its cap; with `agent`, what that agent would get at each. */
export function useLlmChoices(agent?: string) {
	return useQuery<LlmChoice[]>({
		queryKey: agentKeys.llms(agent),
		queryFn: async ({ signal }) => {
			const { data, error } = agent
				? await api.GET("/api/agents/{agent_id}/llms", {
						params: { path: { agent_id: agent } },
						signal,
					})
				: await api.GET("/api/agents/llms", { signal });
			return data ?? fail(error);
		},
	});
}

export function useCreateAgent() {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: async (body: AgentIn) => {
			const { data, error } = await api.POST("/api/agents", { body });
			return data ?? fail(error);
		},
		onSuccess: () => queries.invalidateQueries({ queryKey: agentKeys.all }),
	});
}

export function useSaveAgent(id: string) {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: async (body: AgentIn) => {
			const { data, error } = await api.PUT("/api/agents/{agent_id}", {
				params: { path: { agent_id: id } },
				body,
			});
			return data ?? fail(error);
		},
		onSuccess: (agent) => {
			queries.setQueryData(agentKeys.one(id), agent);
			return queries.invalidateQueries({ queryKey: agentKeys.all });
		},
	});
}

/** Delete an agent (not a built-in); its runs stay and read "agent deleted". */
export function useDeleteAgent() {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: async (id: string) => {
			const { error } = await api.DELETE("/api/agents/{agent_id}", {
				params: { path: { agent_id: id } },
			});
			if (error) fail(error);
		},
		// Not awaited: the deleted agent's own query would refetch to a 404 before the caller moves on.
		onSuccess: () => {
			void queries.invalidateQueries({ queryKey: agentKeys.all });
		},
	});
}

/** The agent as `AgentIn`, for a save that changes only some of it. */
export function agentIn(agent: Agent, change: Partial<AgentIn> = {}): AgentIn {
	return {
		name: agent.name,
		instructions: agent.instructions,
		connection_id: agent.connection_id,
		llm: agent.llm,
		fallback_connection_id: agent.fallback_connection_id,
		fallback_llm: agent.fallback_llm,
		max_steps: agent.max_steps,
		max_tokens: agent.max_tokens,
		max_run_tokens: agent.max_run_tokens,
		...change,
	};
}

/** A run that can still change: running, or waiting for the person's approval. */
const LIVE = new Set(["running", "waiting"]);

/** One page of runs, filtered and counted by the engine; read again while one runs or waits. */
export function useRuns(f: RunFilters) {
	return useQuery<RunPage>({
		queryKey: agentKeys.runs(f),
		placeholderData: keepPreviousData,
		refetchInterval: (query) =>
			query.state.data?.runs.some((r) => LIVE.has(r.state ?? ""))
				? 3000
				: false,
		queryFn: async ({ signal }) => {
			const { data, error } = await api.GET("/api/agents/runs", {
				params: {
					query: {
						agent: f.agent || undefined,
						status: f.status || undefined,
						source: f.source || undefined,
						since: f.today ? startOfToday() : undefined,
						offset: f.page * RUNS_PAGE,
						limit: RUNS_PAGE,
					},
				},
				signal,
			});
			return data ?? fail(error);
		},
	});
}

/** One run with its turns and steps; a running or waiting run reads again every few seconds. */
export function useRun(id: string) {
	return useQuery<RunDetail>({
		queryKey: agentKeys.run(id),
		refetchInterval: (query) =>
			LIVE.has(query.state.data?.state ?? "") ? 3000 : false,
		queryFn: async ({ signal }) => {
			const { data, error } = await api.GET("/api/agents/runs/{run_id}", {
				params: { path: { run_id: id } },
				signal,
			});
			return data ?? fail(error);
		},
	});
}

/** Each of the person's policies, with whether it fits this agent's instructions. */
export function useFits(agent: string, enabled = true) {
	return useQuery<Fit[]>({
		queryKey: agentKeys.fits(agent),
		enabled,
		queryFn: async ({ signal }) => {
			const { data, error } = await api.POST("/api/policies/fit", {
				body: { agent_id: agent },
				signal,
			});
			return data ?? fail(error);
		},
	});
}

/** Attach a policy as the agent's job; it replaces the one it had. Needs a fresh sign-in. */
export function useAttachJob(agent: string) {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: async (policy: string) => {
			const { data, error } = await api.POST(
				"/api/policies/{policy_id}/attachments",
				{
					params: { path: { policy_id: policy } },
					body: { agent_id: agent, connection_id: null },
				},
			);
			return data ?? fail(error);
		},
		onSuccess: () => queries.invalidateQueries({ queryKey: agentKeys.all }),
	});
}

/** What the agent may see and call when it sends to `destination` (a connection id); in `graph`, its models' fields too. */
export function useCheck(agent: string, destination: string, graph: string) {
	return useQuery<Check>({
		queryKey: agentKeys.check(agent, destination, graph),
		enabled: !!destination,
		queryFn: async ({ signal }) => {
			const { data, error } = await api.GET("/api/policies/check", {
				params: { query: { agent, destination, graph: graph || undefined } },
				signal,
			});
			return data ?? fail(error);
		},
	});
}

export function usePolicy(id: string | undefined) {
	return useQuery<Policy>({
		queryKey: ["policies", id ?? ""],
		enabled: !!id,
		queryFn: async ({ signal }) => {
			const { data, error } = await api.GET("/api/policies/{policy_id}", {
				params: { path: { policy_id: id ?? "" } },
				signal,
			});
			return data ?? fail(error);
		},
	});
}

/**
 * Set the mode of the tool a step was refused on, in the policy that refused it (`connection` null for
 * Invana's own tools); how many agents share that policy.
 */
export async function setToolMode(
	policy: string,
	connection: string | null,
	tool: string,
	mode: components["schemas"]["Mode"],
): Promise<{ agents: number }> {
	const { data, error } = await api.POST("/api/policies/{policy_id}/tools", {
		params: { path: { policy_id: policy } },
		body: { connection_id: connection, tool, mode },
	});
	return data ?? fail(error);
}

/** What one step sent, as the activity record holds it. Needs a fresh sign-in, so it is read on demand. */
export async function readStepEvent(step: string): Promise<StepEvent> {
	const { data, error } = await api.GET("/api/activity/events/{step_id}", {
		params: { path: { step_id: step } },
	});
	return data ?? fail(error);
}

/** Run the agent in `graph`; yields the run's events. Aborting the stream ends the run. */
export async function* runAgent(
	agent: string,
	body: { graph: string; task: string | null },
	signal: AbortSignal,
): AsyncGenerator<TurnEvent> {
	const { response, error } = await api.POST("/api/agents/{agent_id}/run", {
		params: { path: { agent_id: agent } },
		body,
		parseAs: "stream",
		signal,
	});
	if (error !== undefined) fail(error);
	yield* turnEvents(response, connection.report);
}
