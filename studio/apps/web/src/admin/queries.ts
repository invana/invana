/**
 * The Admin page through the engine: users (`/api/users`) and who is the last active platform admin.
 * Every call throws the engine's problem body on failure; show it with `problemMessage`.
 */
import type { components } from "@invana-studio/api-client";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/app/session";

export type AdminUser = components["schemas"]["AdminUserOut"];
export type NewUser = components["schemas"]["NewUserIn"];
export type UserChange = components["schemas"]["UserPatch"];

async function unwrap<T>(
	call: Promise<{ data?: T; error?: unknown }>,
): Promise<T> {
	const { data, error } = await call;
	if (error !== undefined) throw error;
	return data as T;
}

export const createUser = (body: NewUser) =>
	unwrap(api.POST("/api/users", { body }));

export const changeUser = (id: string, body: UserChange) =>
	unwrap(
		api.PATCH("/api/users/{user_id}", {
			params: { path: { user_id: id } },
			body,
		}),
	);

/**
 * The one active platform admin, when there is exactly one: the engine refuses to demote or
 * deactivate them (409 `last_admin`), so the row menu says so before it is tried. Reads again when `version` moves.
 */
export function useLastAdmin(version: number) {
	return useQuery({
		queryKey: ["admin", "last-admin", version] as const,
		queryFn: async () => {
			const found = await unwrap(
				api.GET("/api/users", {
					params: { query: { admin: true, active: true, limit: 2 } },
				}),
			);
			return found.total === 1 ? found.users[0].id : null;
		},
	});
}
