/**
 * Reading and changing connections through the engine, with TanStack Query.
 *
 * Every call throws the engine's problem body on failure, so a screen can show
 * it with `problemMessage`.
 */
import type { components } from "@invana-studio/api-client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/app/session";

export type ConnectorKind = components["schemas"]["ConnectorKindOut"];
export type Connection = components["schemas"]["ConnectionOut"];
export type ConnectionCheck = components["schemas"]["ConnectionCheck"];
export type Values = Record<string, string | null>;

async function unwrap<T>(
	call: Promise<{ data?: T; error?: unknown }>,
): Promise<T> {
	const { data, error } = await call;
	if (error !== undefined) throw error;
	return data as T;
}

const keys = {
	connections: ["connections"] as const,
	connection: (id: string) => ["connections", id] as const,
};

export function useConnectorKinds() {
	return useQuery({
		queryKey: ["connectors"],
		queryFn: () => unwrap(api.GET("/api/connectors")),
	});
}

export function useConnections() {
	return useQuery({
		queryKey: keys.connections,
		queryFn: () => unwrap(api.GET("/api/connections")),
	});
}

export function useSchema(id: string) {
	return useQuery({
		queryKey: [...keys.connection(id), "schema"],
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
		onSuccess: () => queries.invalidateQueries({ queryKey: keys.connections }),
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
		onSuccess: () => queries.invalidateQueries({ queryKey: keys.connections }),
	});
}

/** Check a saved connection, or unsaved settings for a kind. */
export function useCheck() {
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
	});
}
