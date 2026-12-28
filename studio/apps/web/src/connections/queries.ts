/**
 * Reading and changing connections through the engine, with TanStack Query.
 *
 * Every call throws the engine's problem body on failure, so a screen can show
 * it with `problemMessage`.
 */
import type { components } from "@invana-studio/api-client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/app/session";

export type Connector = components["schemas"]["ConnectorOut"];
export type ConnectorDetail = components["schemas"]["ConnectorDetailOut"];
export type Connection = components["schemas"]["ConnectionOut"];
export type ConnectionCheck = components["schemas"]["ConnectionCheck"];
export type ToolInfo = components["schemas"]["ToolOut"];
export type ToolResult = components["schemas"]["ToolResult"];
export type Values = Record<string, string | null>;
export type Stats = components["schemas"]["Stats"];
export type UsageList = components["schemas"]["UsageList"];
export type ConnectionUsage = components["schemas"]["ConnectionUsage"];
export type IndexInfo = components["schemas"]["IndexInfo"];
export type BoardTab = "overview" | "usage";
export type Dataset = components["schemas"]["Dataset"];
export type SignInStart = components["schemas"]["StartOut"];
export type SignInState = components["schemas"]["PendingOut"];
export type LlmInfo = components["schemas"]["LlmOut"];
export type Job = components["schemas"]["Job"];

/** The jobs an LLM can be the default for, by their label. */
export const JOBS: Record<Job, string> = {
	assistant: "Assistant",
	draft_models: "Drafting models",
	explain_queries: "Explaining queries",
};
export type LlmDefaults = components["schemas"]["DefaultsOut"];
export type LlmChoice = components["schemas"]["DefaultOut"];
export type Generated = components["schemas"]["Generated"];

async function unwrap<T>(
	call: Promise<{ data?: T; error?: unknown }>,
): Promise<T> {
	const { data, error } = await call;
	if (error !== undefined) throw error;
	return data as T;
}

const keys = {
	connectors: ["connectors"] as const,
	connections: ["connections"] as const,
	connection: (id: string) => ["connections", id] as const,
};

/** The installed connectors, from their manifests. */
export function useConnectors() {
	return useQuery({
		queryKey: keys.connectors,
		queryFn: () => unwrap(api.GET("/api/connectors")),
	});
}

/** A connector kind's display name ("neo4j" → "Neo4j"), the kind itself until the connectors are read. */
export function useConnectorTitle(): (kind: string) => string {
	const connectors = useConnectors().data;
	return (kind) => connectors?.find((c) => c.kind === kind)?.title ?? kind;
}

/** One connector and the settings it takes (admins only). */
export function useConnector(kind: string) {
	return useQuery({
		queryKey: [...keys.connectors, kind],
		queryFn: () =>
			unwrap(api.GET("/api/connectors/{kind}", { params: { path: { kind } } })),
	});
}

export function useConnections() {
	return useQuery({
		queryKey: keys.connections,
		queryFn: () => unwrap(api.GET("/api/connections")),
	});
}

/** The graph databases no Graph is over yet: what New Graph may choose from. */
export function useFreeGraphDatabases() {
	return useQuery({
		queryKey: [...keys.connections, "free-graph-databases"],
		queryFn: () =>
			unwrap(
				api.GET("/api/connections", {
					params: { query: { category: "graph-database", free: true } },
				}),
			),
	});
}

export function useSchema(id: string, enabled = true) {
	return useQuery({
		queryKey: [...keys.connection(id), "schema"],
		enabled,
		queryFn: () =>
			unwrap(
				api.GET("/api/connections/{connection_id}/schema", {
					params: { path: { connection_id: id } },
				}),
			),
	});
}

export function useSample(id: string, label: string | null) {
	return useQuery({
		queryKey: [...keys.connection(id), "nodes", label],
		enabled: label !== null,
		queryFn: () =>
			unwrap(
				api.GET("/api/connections/{connection_id}/nodes", {
					params: {
						path: { connection_id: id },
						query: { label: label ?? "", limit: 50 },
					},
				}),
			),
	});
}

/** Every index and uniqueness constraint a graph holds (admins only). */
export function useIndexes(id: string, enabled = true) {
	return useQuery({
		queryKey: [...keys.connection(id), "indexes"],
		enabled,
		queryFn: () =>
			unwrap(
				api.GET("/api/connections/{connection_id}/indexes", {
					params: { path: { connection_id: id } },
				}),
			),
	});
}

/** Every dataset a source holds, with its kind, count and fields. */
export function useDatasets(id: string, enabled = true) {
	return useQuery({
		queryKey: [...keys.connection(id), "datasets"],
		enabled,
		queryFn: () =>
			unwrap(
				api.GET("/api/connections/{connection_id}/datasets", {
					params: { path: { connection_id: id } },
				}),
			),
	});
}

/** The first rows of one dataset. */
export function useRows(id: string, dataset: string | null) {
	return useQuery({
		queryKey: [...keys.connection(id), "rows", dataset],
		enabled: dataset !== null,
		queryFn: () =>
			unwrap(
				api.GET("/api/connections/{connection_id}/rows", {
					params: {
						path: { connection_id: id },
						query: { dataset: dataset ?? "", limit: 50 },
					},
				}),
			),
	});
}

/** Read what a connection holds from its source; the engine stores it on the connection. */
export function useStats(id: string) {
	const queries = useQueryClient();
	return useQuery({
		queryKey: [...keys.connection(id), "stats"],
		retry: false,
		queryFn: async () => {
			const stats = await unwrap(
				api.GET("/api/connections/{connection_id}/stats", {
					params: { path: { connection_id: id } },
				}),
			);
			void queries.invalidateQueries({ queryKey: keys.connections });
			return stats;
		},
	});
}

/** How each of the caller's connections was used in the last 30 days, with the totals. */
export function useConnectionsUsage() {
	return useQuery({
		queryKey: [...keys.connections, "usage"],
		queryFn: () => unwrap(api.GET("/api/connections/usage")),
	});
}

/** A connection's Overview or Usage board, filled by the engine; `version` refetches it when the figures move. */
export function useBoard(id: string, tab: BoardTab, version = 0) {
	return useQuery({
		queryKey: [...keys.connection(id), "board", tab, version],
		queryFn: () =>
			unwrap(
				api.GET("/api/connections/{connection_id}/board", {
					params: { path: { connection_id: id }, query: { tab } },
				}),
			),
	});
}

/** The Graphs over each connection: what uses it. */
export function useGraphs() {
	return useQuery({
		queryKey: ["graphs"],
		queryFn: () => unwrap(api.GET("/api/graphs")),
	});
}

/** A connection's tools: who may call each, what it covers and the features using it. */
export function useTools(id: string, enabled = true) {
	return useQuery({
		queryKey: [...keys.connection(id), "tools"],
		enabled,
		queryFn: () =>
			unwrap(
				api.GET("/api/connections/{connection_id}/tools", {
					params: { path: { connection_id: id } },
				}),
			),
	});
}

/** Switch tools on or off (`null` for a tool returns it to its default); `null` resets every tool. */
export function useToolAccess(id: string) {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: (access: Record<string, boolean | null> | null) =>
			unwrap(
				api.PATCH("/api/connections/{connection_id}/tools", {
					params: { path: { connection_id: id } },
					body: { access },
				}),
			),
		onSuccess: (data) =>
			queries.setQueryData([...keys.connection(id), "tools"], data),
	});
}

/** Call a tool by name with JSON arguments, when it is on. */
export function useCallTool(id: string) {
	return useMutation({
		mutationFn: (input: { name: string; arguments: Record<string, unknown> }) =>
			unwrap(
				api.POST("/api/connections/{connection_id}/tools/{name}/call", {
					params: { path: { connection_id: id, name: input.name } },
					body: input.arguments,
				}),
			),
	});
}

/** Create a connection, or change one when `id` is given. */
export function useSaveConnection() {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: (input: {
			id?: string;
			name: string;
			kind: string;
			/** Left out, the settings stay as they are. */
			config?: Values;
			/** A finished sign-in whose tokens the connection takes. */
			oauthPendingId?: string | null;
			/** A new connection starts with every tool that writes switched off. */
			readOnly?: boolean;
		}) =>
			input.id
				? unwrap(
						api.PATCH("/api/connections/{connection_id}", {
							params: { path: { connection_id: input.id } },
							body: {
								name: input.name,
								config: input.config,
								oauth_pending_id: input.oauthPendingId,
							},
						}),
					)
				: unwrap(
						api.POST("/api/connections", {
							body: {
								name: input.name,
								kind: input.kind,
								config: input.config ?? {},
								oauth_pending_id: input.oauthPendingId,
								read_only: input.readOnly ?? false,
							},
						}),
					),
		onSuccess: () => {
			void queries.invalidateQueries({ queryKey: keys.connections });
			void queries.invalidateQueries({ queryKey: keys.connectors });
		},
	});
}

/** The Graph and LLM defaults that stop a connection's delete, and what goes with it; read while it is confirmed. */
export function useConnectionDeleteImpact(id: string, enabled: boolean) {
	return useQuery({
		queryKey: [...keys.connections, id, "delete-impact"],
		enabled,
		staleTime: 0,
		queryFn: () =>
			unwrap(
				api.GET("/api/connections/{connection_id}/delete-impact", {
					params: { path: { connection_id: id } },
				}),
			),
	});
}

export function useDeleteConnection() {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: (id: string) =>
			unwrap(
				api.DELETE("/api/connections/{connection_id}", {
					params: { path: { connection_id: id } },
				}),
			),
		onSuccess: () => {
			void queries.invalidateQueries({ queryKey: keys.connections });
			void queries.invalidateQueries({ queryKey: keys.connectors });
		},
	});
}

/**
 * Check a saved connection (the engine stores the result on it), or unsaved
 * settings for a kind (nothing is stored).
 */
export function useCheck() {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: (
			input:
				| { id: string }
				| { kind: string; config: Values; oauthPendingId?: string | null },
		): Promise<ConnectionCheck> =>
			"id" in input
				? unwrap(
						api.POST("/api/connections/{connection_id}/check", {
							params: { path: { connection_id: input.id } },
						}),
					)
				: unwrap(
						api.POST("/api/connectors/{kind}/check", {
							params: {
								path: { kind: input.kind },
								query: { oauth_pending_id: input.oauthPendingId },
							},
							body: input.config,
						}),
					),
		onSuccess: (_, input) => {
			if ("id" in input)
				void queries.invalidateQueries({ queryKey: keys.connections });
		},
	});
}

/**
 * Start an OAuth sign-in for a saved connection or for unsaved settings. The
 * engine answers the URL to open, or that the server needs a client ID and
 * secret first.
 */
export function useStartSignIn() {
	return useMutation({
		mutationFn: (input: {
			connectionId?: string;
			kind?: string;
			url?: string;
			clientId?: string;
			clientSecret?: string;
		}) =>
			unwrap(
				api.POST("/api/connections/oauth/start", {
					body: {
						connection_id: input.connectionId,
						kind: input.kind,
						url: input.url,
						client_id: input.clientId || null,
						client_secret: input.clientSecret || null,
					},
				}),
			),
	});
}

/** Where a started sign-in stands, asked every second while it waits. */
export function useSignInState(pendingId: string | null) {
	const queries = useQueryClient();
	return useQuery({
		queryKey: ["sign-in", pendingId],
		enabled: pendingId !== null,
		refetchInterval: (query) =>
			query.state.data?.status === "waiting" ? 1000 : false,
		queryFn: async () => {
			const state = await unwrap(
				api.GET("/api/connections/oauth/{pending_id}", {
					params: { path: { pending_id: pendingId ?? "" } },
				}),
			);
			if (state.status === "signed_in")
				void queries.invalidateQueries({ queryKey: keys.connections });
			return state;
		},
	});
}

/** Sign a connection out: the engine asks the server to revoke its tokens, and deletes them. */
export function useSignOut() {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: (id: string) =>
			unwrap(
				api.DELETE("/api/connections/{connection_id}/oauth", {
					params: { path: { connection_id: id } },
				}),
			),
		onSuccess: () => {
			void queries.invalidateQueries({ queryKey: keys.connections });
		},
	});
}

/** A provider's LLMs, each with whether it is in use and the jobs it is the default for. */
export function useLlms(id: string) {
	return useQuery({
		queryKey: [...keys.connection(id), "llms"],
		queryFn: () =>
			unwrap(
				api.GET("/api/connections/{connection_id}/llms", {
					params: { path: { connection_id: id } },
				}),
			),
	});
}

/** Switch LLMs on or off. */
export function useSetLlms(id: string) {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: (llms: Record<string, { in_use: boolean } | null>) =>
			unwrap(
				api.PATCH("/api/connections/{connection_id}/llms", {
					params: { path: { connection_id: id } },
					body: { llms },
				}),
			),
		onSuccess: (listed) => {
			queries.setQueryData([...keys.connection(id), "llms"], listed);
			void queries.invalidateQueries({ queryKey: ["llm-defaults"] });
			void queries.invalidateQueries({ queryKey: keys.connections });
		},
	});
}

/** One answer from an LLM in use; the engine records it with its tokens. */
export function useGenerate(id: string) {
	return useMutation({
		mutationFn: (input: { llm: string; prompt: string; maxTokens: number }) =>
			unwrap(
				api.POST("/api/connections/{connection_id}/generate", {
					params: { path: { connection_id: id } },
					body: {
						llm: input.llm,
						messages: [{ role: "user", text: input.prompt }],
						max_tokens: input.maxTokens,
					},
				}),
			),
	});
}

/** The caller's default LLM for each job, and every LLM in use to pick from. */
export function useLlmDefaults() {
	return useQuery({
		queryKey: ["llm-defaults"],
		queryFn: () => unwrap(api.GET("/api/llm-defaults")),
	});
}

/** Set or clear the caller's default LLM for a job. */
export function useSetLlmDefault() {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: (input: { job: Job; choice: LlmChoice | null }) =>
			unwrap(
				api.PUT("/api/llm-defaults", {
					body: {
						[input.job]: input.choice
							? {
									connection_id: input.choice.connection_id,
									llm: input.choice.llm,
								}
							: null,
					},
				}),
			),
		onSuccess: (saved) => {
			queries.setQueryData(["llm-defaults"], saved);
			void queries.invalidateQueries({ queryKey: keys.connections });
		},
	});
}
