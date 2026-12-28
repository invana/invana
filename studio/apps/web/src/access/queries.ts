/**
 * The person's access policies, what sees nothing, and every read and write the policy pages make.
 *
 * | Hook | Reads or writes |
 * |---|---|
 * | `usePolicies` | `GET /api/policies`, in one Graph or every Graph, used as a job or a cap or either |
 * | `useSeesNothing` | `GET /api/policies/sees-nothing`: agents with no job, LLM providers and MCP servers with no cap |
 * | `useOverview` | `GET /api/policies/overview`: the agents, policies and destinations (Private or Cloud, their cap) |
 * | `useLimits` · `useImpact` | `GET /api/policies/{id}/limits` · `POST /api/policies/{id}/impact` (nothing saved) |
 * | `useHistory` · `useAgentFits` | `GET /api/policies/{id}/history`: every change · `GET /api/policies/{id}/fits`: each agent's fit, no LLM |
 * | `useSuggestion` | `POST /api/policies/suggest`: a draft from an agent's instructions; nothing saved |
 * | `useCreatePolicy` · `useSavePolicy` · `useDeletePolicy` | `POST` · `PUT` · `DELETE /api/policies` |
 * | `useAttach` · `useDetach` | `POST` · `DELETE /api/policies/{id}/attachments`, an agent's job or a connection's cap |
 * | `useModelCatalog` | every Graph of the person and its models, for **+ Add a model** |
 * | `useRecordsCount` · `usePreview` | `POST /api/policies/records/count` · `/preview`: a type's Which records counted, and one record as a tool call carries it, before saving |
 *
 * A write that shows more (a level raised, a model, path or tool added, a job attached, a cap on a Cloud
 * destination) answers 401 `auth.reauth_required`: run it through `useFreshSignIn().run`.
 *
 * Every figure is the engine's; the pages only format it.
 */

import type { components } from "@invana-studio/api-client";
import {
	keepPreviousData,
	useMutation,
	useQueries,
	useQuery,
	useQueryClient,
} from "@tanstack/react-query";
import { agentKeys, type Policy, ProblemError } from "@/agents/queries";
import { api } from "@/app/session";
import { type ModelSummary, modelKeys, useGraphs } from "@/model/queries";

export type { Policy };
export type PolicyIn = components["schemas"]["PolicyIn"];
export type Level = components["schemas"]["Level"];
export type FileAccess = components["schemas"]["FileAccess"];
export type SeesNothing = components["schemas"]["SeesNothing"];
export type Overview = components["schemas"]["Overview"];
export type Destination = components["schemas"]["MapDestination"];
export type Limit = components["schemas"]["Limit"];
export type HistoryRow = components["schemas"]["HistoryRow"];
export type AgentFit = components["schemas"]["AgentFit"];
export type Gain = components["schemas"]["Gain"];
export type Impact = components["schemas"]["Impact"];
export type Suggestion =
	components["schemas"]["invana__backend__policies__suggest__Suggestion"];
export type UsedAs = components["schemas"]["AttachedAs"];
export type Filter = components["schemas"]["Filter"];
export type SealedFilter = components["schemas"]["SealedFilter"];
export type Matched = components["schemas"]["Matched"];
export type Preview = components["schemas"]["Preview"];
export type StoreView = components["schemas"]["StoreView"];

export const policyKeys = {
	all: ["policies"] as const,
	list: (graph: string, as = "") => ["policies", "list", graph, as] as const,
	/** The same key as the agents' `usePolicy`, so one read serves both. */
	one: (id: string) => ["policies", id] as const,
	seesNothing: ["policies", "sees-nothing"] as const,
	overview: (graph = "") => ["policies", "overview", graph] as const,
	limits: (id: string) => ["policies", "limits", id] as const,
	store: (id: string, store: string) =>
		["policies", "store", id, store] as const,
	history: (id: string) => ["policies", "history", id] as const,
	fits: (id: string) => ["policies", "fits", id] as const,
	impact: (id: string, body: PolicyIn, version?: number) =>
		["policies", "impact", id, version, body] as const,
	suggest: (agent: string) => ["policies", "suggest", agent] as const,
};

function fail(error: unknown): never {
	throw new ProblemError(error);
}

/** The policy as `PolicyIn`, for a save or a copy. */
export function policyIn(p: Policy, change: Partial<PolicyIn> = {}): PolicyIn {
	return {
		name: p.name,
		note: p.note,
		models: p.models,
		fields: p.fields,
		records: p.records,
		paths: p.paths,
		tools: p.tools,
		...change,
	};
}

/** The person's policies; in `graph` only those whose Models tab names it; `as` only those used as a job or a cap. */
export function usePolicies(graph = "", as?: UsedAs) {
	return useQuery<Policy[]>({
		queryKey: policyKeys.list(graph, as),
		queryFn: async ({ signal }) => {
			const { data, error } = await api.GET("/api/policies", {
				params: { query: { graph: graph || undefined, as } },
				signal,
			});
			return data ?? fail(error);
		},
	});
}

/** What sees nothing: an agent with no job, an LLM provider or MCP server with no cap. */
export function useSeesNothing() {
	return useQuery<SeesNothing[]>({
		queryKey: policyKeys.seesNothing,
		queryFn: async ({ signal }) => {
			const { data, error } = await api.GET("/api/policies/sees-nothing", {
				signal,
			});
			return data ?? fail(error);
		},
	});
}

/** The person's agents, policies and destinations: each destination Private or Cloud, with its cap; in `graph`
 * only the policies with a model there and their agents. */
export function useOverview(graph = "") {
	return useQuery<Overview>({
		queryKey: policyKeys.overview(graph),
		queryFn: async ({ signal }) => {
			const { data, error } = await api.GET("/api/policies/overview", {
				params: { query: { graph: graph || undefined } },
				signal,
			});
			return data ?? fail(error);
		},
	});
}

/** Per agent this policy is the job of, at each place it sends: the cap there and what it holds back. */
/** Every change of the policy, newest first: who, when, what, and whether it showed more. */
export function useHistory(id: string, enabled = true) {
	return useQuery<HistoryRow[]>({
		queryKey: policyKeys.history(id),
		enabled,
		queryFn: async ({ signal }) => {
			const { data, error } = await api.GET(
				"/api/policies/{policy_id}/history",
				{ params: { path: { policy_id: id } }, signal },
			);
			return data ?? fail(error);
		},
	});
}

/** The policy against each of the person's agents, drafted by names only: what each agent's job needs. */
export function useAgentFits(id: string, enabled = true) {
	return useQuery<AgentFit[]>({
		queryKey: policyKeys.fits(id),
		enabled,
		queryFn: async ({ signal }) => {
			const { data, error } = await api.GET("/api/policies/{policy_id}/fits", {
				params: { path: { policy_id: id } },
				signal,
			});
			return data ?? fail(error);
		},
	});
}

export function useLimits(id: string) {
	return useQuery<Limit[]>({
		queryKey: policyKeys.limits(id),
		queryFn: async ({ signal }) => {
			const { data, error } = await api.GET(
				"/api/policies/{policy_id}/limits",
				{
					params: { path: { policy_id: id } },
					signal,
				},
			);
			return data ?? fail(error);
		},
	});
}

/** A store's folders as the saved policy sees them, each at its access; `listed: false` when it can't be read. */
export function useStoreView(id: string, store: string) {
	return useQuery<StoreView>({
		queryKey: policyKeys.store(id, store),
		queryFn: async ({ signal }) => {
			const { data, error } = await api.GET(
				"/api/policies/{policy_id}/stores/{connection_id}",
				{
					params: { path: { policy_id: id, connection_id: store } },
					signal,
				},
			);
			return data ?? fail(error);
		},
	});
}

/** Who would get more, and of what, were the policy `body`; nothing is saved. */
export function useImpact(
	id: string,
	body: PolicyIn,
	{ enabled = true, version }: { enabled?: boolean; version?: number } = {},
) {
	return useQuery<Impact>({
		queryKey: policyKeys.impact(id, body, version),
		enabled,
		// The list a person confirms stays the one they read: it is read again when asked for, never behind them.
		staleTime: Number.POSITIVE_INFINITY,
		gcTime: 0,
		queryFn: async ({ signal }) => {
			const { data, error } = await api.POST(
				"/api/policies/{policy_id}/impact",
				{
					params: { path: { policy_id: id }, query: { version } },
					body,
					signal,
				},
			);
			return data ?? fail(error);
		},
	});
}

/** How many of `type`'s records `where` keeps, of all it holds; while `where` is empty, nothing is asked. */
export function useRecordsCount(graph: string, type: string, where: Filter[]) {
	return useQuery<Matched>({
		queryKey: ["policies", "records", graph, type, where],
		enabled: where.length > 0,
		placeholderData: keepPreviousData,
		queryFn: async ({ signal }) => {
			const { data, error } = await api.POST("/api/policies/records/count", {
				body: { graph, type, where },
				signal,
			});
			return data ?? fail(error);
		},
	});
}

/**
 * Each Which records filter on a field the tabs seal, with the row that seals it: what Save would refuse as
 * `policy.invalid`. The engine resolves every target (a field, a type, `*`, a tag); nothing is saved.
 */
export function useSealedFilters(tabs: PolicyIn) {
	const { models, fields, records } = tabs;
	return useQuery<SealedFilter[]>({
		queryKey: ["policies", "sealed", models, fields, records],
		placeholderData: keepPreviousData,
		queryFn: async ({ signal }) => {
			if (records.length === 0) return [];
			const { data, error } = await api.POST("/api/policies/sealed", {
				body: { ...tabs, name: "Draft" },
				signal,
			});
			return data ?? fail(error);
		},
	});
}

/** The first record of `type` inside the tabs' Which records, at the levels the tabs give; nothing is saved. */
export function usePreview(tabs: PolicyIn, graph: string, type: string) {
	return useQuery<Preview>({
		queryKey: ["policies", "preview", graph, type, tabs],
		enabled: !!graph && !!type,
		placeholderData: keepPreviousData,
		queryFn: async ({ signal }) => {
			// The wizard's draft has no name until its last step; the preview doesn't read it.
			const named = { ...tabs, name: tabs.name.trim() || "Draft" };
			const { data, error } = await api.POST("/api/policies/preview", {
				body: { tabs: named, graph, type },
				signal,
			});
			return data ?? fail(error);
		},
	});
}

/** A draft from the agent's instructions, each row with the words it came from; every drafted tool starts at Deny. */
export function useSuggestion(agent: string) {
	return useQuery<Suggestion>({
		queryKey: policyKeys.suggest(agent),
		enabled: !!agent,
		staleTime: Number.POSITIVE_INFINITY,
		queryFn: async ({ signal }) => {
			const { data, error } = await api.POST("/api/policies/suggest", {
				body: { agent_id: agent },
				signal,
			});
			return data ?? fail(error);
		},
	});
}

/** After a write: the lists, the map, what sees nothing and the agents' jobs are read again. */
function useSettle() {
	const queries = useQueryClient();
	/** `policy`: the changed one, put straight into the cache; `gone`: a deleted one's id, never read again. */
	return (policy?: Policy, gone?: string) => {
		if (policy) queries.setQueryData(policyKeys.one(policy.id), policy);
		if (gone) queries.removeQueries({ queryKey: policyKeys.one(gone) });
		const kept = policy?.id ?? gone;
		void queries.invalidateQueries({
			queryKey: policyKeys.all,
			predicate: (q) => q.queryKey[1] !== kept,
		});
		void queries.invalidateQueries({ queryKey: agentKeys.all });
	};
}

/** Make a policy; `draftedFor` is the agent whose instructions it was made from, and with `attach` it is made that
 * agent's job in the same call. */
export function useCreatePolicy(draftedFor?: string) {
	const settle = useSettle();
	return useMutation({
		mutationFn: async ({
			attach,
			...body
		}: PolicyIn & { attach?: boolean }) => {
			const { data, error } = await api.POST("/api/policies", {
				params: {
					query: {
						drafted_for: draftedFor || undefined,
						attach: attach && draftedFor ? true : undefined,
					},
				},
				body,
			});
			return data ?? fail(error);
		},
		onSuccess: (policy: Policy) => settle(policy),
	});
}

/** Replace the policy's tabs with `body`; one that shows more needs a fresh sign-in. */
export function useSavePolicy(id: string) {
	const settle = useSettle();
	return useMutation({
		mutationFn: async (body: PolicyIn) => {
			const { data, error } = await api.PUT("/api/policies/{policy_id}", {
				params: { path: { policy_id: id } },
				body,
			});
			return data ?? fail(error);
		},
		onSuccess: (policy: Policy) => settle(policy),
	});
}

/** Delete a policy that is neither the starter nor attached. */
export function useDeletePolicy() {
	const settle = useSettle();
	return useMutation({
		mutationFn: async (id: string) => {
			const { error } = await api.DELETE("/api/policies/{policy_id}", {
				params: { path: { policy_id: id } },
			});
			if (error) fail(error);
		},
		onSuccess: (_, id) => settle(undefined, id),
	});
}

/** What to attach to or detach from: an agent (its job) or a connection (its cap). */
export type Target = { agent_id: string } | { connection_id: string };

/** Attach the policy; it replaces the job or cap the target had. A job, or a cap on a Cloud destination, needs a fresh sign-in. */
export function useAttach() {
	const settle = useSettle();
	return useMutation({
		mutationFn: async ({ policy, to }: { policy: string; to: Target }) => {
			const { data, error } = await api.POST(
				"/api/policies/{policy_id}/attachments",
				{ params: { path: { policy_id: policy } }, body: to },
			);
			return data ?? fail(error);
		},
		onSuccess: (policy: Policy) => settle(policy),
	});
}

/** Detach the policy; the target sees nothing until another is attached. */
export function useDetach() {
	const settle = useSettle();
	return useMutation({
		mutationFn: async ({ policy, from }: { policy: string; from: Target }) => {
			const { data, error } = await api.DELETE(
				"/api/policies/{policy_id}/attachments",
				{ params: { path: { policy_id: policy }, query: from } },
			);
			return data ?? fail(error);
		},
		onSuccess: (policy: Policy) => settle(policy),
	});
}

/** One model a policy may cover: its Graph and its summary. */
export interface CatalogModel {
	graph: string;
	model: ModelSummary;
}

/** Every Graph of the person and the models in each, for **+ Add a model**; the cache is the Model pages'. */
export function useModelCatalog() {
	const graphs = useGraphs();
	const lists = useQueries({
		queries: (graphs.data ?? []).map((g) => ({
			queryKey: modelKeys.models(g.name),
			queryFn: async () => {
				const { data, error } = await api.GET("/api/graphs/{graph}/models", {
					params: { path: { graph: g.name } },
				});
				if (error !== undefined) throw error;
				return data as ModelSummary[];
			},
		})),
	});
	const models: CatalogModel[] = (graphs.data ?? []).flatMap(
		(g, i) => lists[i]?.data?.map((model) => ({ graph: g.name, model })) ?? [],
	);
	return {
		models,
		isPending: graphs.isPending || lists.some((l) => l.isPending),
		error: graphs.error ?? lists.find((l) => l.error)?.error ?? null,
	};
}
