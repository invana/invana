/**
 * Settings › Profile through the engine: the signed-in user's own display name,
 * username, email, password, API keys (and the agent each acts as over MCP) and account. Every call throws the engine's problem body on
 * failure; show it with `problemMessage`.
 */
import type { components } from "@invana-studio/api-client";
import { useAuth } from "@invana-studio/auth";
import {
	keepPreviousData,
	useMutation,
	useQuery,
	useQueryClient,
} from "@tanstack/react-query";
import { api } from "@/app/session";

export type ApiKeyRow = components["schemas"]["ApiKeyOut"];
export type NewApiKey = components["schemas"]["NewApiKeyOut"];
export type SignInRow = components["schemas"]["SignInEventOut"];

const KEYS = ["auth", "api-keys"] as const;

async function unwrap<T>(
	call: Promise<{ data?: T; error?: unknown }>,
): Promise<T> {
	const { data, error } = await call;
	if (error !== undefined) throw error;
	return data as T;
}

/** The user's own sign-ins and failed attempts naming them, the newest `limit`. */
export function useSignIns(limit: number) {
	return useQuery({
		queryKey: ["auth", "sign-ins", limit] as const,
		queryFn: () =>
			unwrap(api.GET("/api/auth/sign-ins", { params: { query: { limit } } })),
		placeholderData: keepPreviousData,
	});
}

export function useApiKeys() {
	return useQuery({
		queryKey: KEYS,
		queryFn: () => unwrap(api.GET("/api/auth/api-keys")),
	});
}

export function useCreateApiKey() {
	const client = useQueryClient();
	return useMutation({
		mutationFn: (name: string) =>
			unwrap(api.POST("/api/auth/api-keys", { body: { name } })),
		onSuccess: () => client.invalidateQueries({ queryKey: KEYS }),
	});
}

/** Set the agent a key acts as over MCP, or none (`null`). */
export function useActAs() {
	const client = useQueryClient();
	return useMutation({
		mutationFn: ({ id, agentId }: { id: string; agentId: string | null }) =>
			unwrap(
				api.PATCH("/api/auth/api-keys/{key_id}", {
					params: { path: { key_id: id } },
					body: { agent_id: agentId },
				}),
			),
		onSuccess: () => client.invalidateQueries({ queryKey: KEYS }),
	});
}

export function useRevokeApiKey() {
	const client = useQueryClient();
	return useMutation({
		mutationFn: async (id: string) => {
			const { error } = await api.DELETE("/api/auth/api-keys/{key_id}", {
				params: { path: { key_id: id } },
			});
			if (error !== undefined) throw error;
		},
		onSuccess: () => client.invalidateQueries({ queryKey: KEYS }),
	});
}

/** What a person changes about themselves; a username or email change carries the current password. */
export type ProfileChange = {
	display_name?: string;
	username?: string;
	email?: string;
	current_password?: string;
};

export function useUpdateProfile() {
	const { setUser } = useAuth();
	return useMutation({
		mutationFn: (body: ProfileChange) =>
			unwrap(api.PATCH("/api/auth/me", { body })),
		onSuccess: setUser,
	});
}

/** The signed-in user with `last_admin`, which the engine works out. */
export function useProfile() {
	return useQuery({
		queryKey: ["auth", "me"] as const,
		queryFn: () => unwrap(api.GET("/api/auth/me")),
	});
}

export function useChangePassword() {
	const { user, setUser } = useAuth();
	return useMutation({
		mutationFn: async (body: {
			current_password: string;
			new_password: string;
		}) => {
			const { error } = await api.POST("/api/auth/password", { body });
			if (error !== undefined) throw error;
		},
		onSuccess: () => {
			if (user) setUser({ ...user, must_change_password: false });
		},
	});
}

/** Deactivate the signed-in account; the caller signs out once it is done. */
export function useDeactivate() {
	return useMutation({
		mutationFn: async (username: string) => {
			const { error } = await api.POST("/api/auth/deactivate", {
				body: { username },
			});
			if (error !== undefined) throw error;
		},
	});
}
