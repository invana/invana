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
export type Role = components["schemas"]["Role"];
export type ToolResult = components["schemas"]["ToolResult"];
export type Values = Record<string, string | null>;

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

/** Set the roles per tool (`null` for a tool returns it to its defaults); `null` resets every tool (admins only). */
export function useToolAccess(id: string) {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: (access: Record<string, Role[] | null> | null) =>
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

/** Call a tool by name with JSON arguments, when the user's role may. */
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
			config: Values;
		}) =>
			input.id
				? unwrap(
						api.PATCH("/api/connections/{connection_id}", {
							params: { path: { connection_id: input.id } },
							body: { name: input.name, config: input.config },
						}),
					)
				: unwrap(
						api.POST("/api/connections", {
							body: {
								name: input.name,
								kind: input.kind,
								config: input.config,
							},
						}),
					),
		onSuccess: () => {
			void queries.invalidateQueries({ queryKey: keys.connections });
			void queries.invalidateQueries({ queryKey: keys.connectors });
		},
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
			input: { id: string } | { kind: string; config: Values },
		): Promise<ConnectionCheck> =>
			"id" in input
				? unwrap(
						api.POST("/api/connections/{connection_id}/check", {
							params: { path: { connection_id: input.id } },
						}),
					)
				: unwrap(
						api.POST("/api/connectors/{kind}/check", {
							params: { path: { kind: input.kind } },
							body: input.config,
						}),
					),
		onSuccess: (_, input) => {
			if ("id" in input)
				void queries.invalidateQueries({ queryKey: keys.connections });
		},
	});
}
