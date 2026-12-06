/**
 * Access › Check access's reads and writes beyond the check itself (`useCheck`, Agents).
 *
 * | Hook | Reads or writes |
 * |---|---|
 * | `useDestinations` | `GET /api/connections`: the LLM providers and MCP servers an agent may send to |
 * | `useMove` | `GET /api/policies/move`: what sending an agent to another LLM would change; nothing is saved |
 * | `useImpact` | `POST /api/policies/{id}/impact`: who would gain what were the cap changed, and who gains nothing and why |
 * | `useSaveCap` | `PUT /api/policies/{id}`: the raised cap; it shows more, so it needs a fresh sign-in |
 *
 * Every figure is the engine's; the page only formats it.
 */

import type { components } from "@invana-studio/api-client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { agentKeys, ProblemError } from "@/agents/queries";
import { api } from "@/app/session";

export type PolicyIn = components["schemas"]["PolicyIn"];
export type Gain = components["schemas"]["Gain"];
export type Destination = components["schemas"]["ConnectionOut"];
export type Move = components["schemas"]["MoveOut"];

/** Where `agent` sends now and after a move to the LLM `llm` of `to`, and each field and path that changes. */
export function useMove(agent: string, to: string, llm: string | null) {
	return useQuery<Move>({
		queryKey: ["policies", "move", agent, to, llm],
		queryFn: async ({ signal }) => {
			const { data, error } = await api.GET("/api/policies/move", {
				params: { query: { agent, to, llm: llm ?? undefined } },
				signal,
			});
			if (!data) throw new ProblemError(error);
			return data;
		},
	});
}

/** The connections a step may be sent to: LLM providers, then MCP servers. */
export function useDestinations() {
	return useQuery<Destination[]>({
		queryKey: ["access", "destinations"],
		queryFn: async ({ signal }) => {
			const [llms, tools] = await Promise.all(
				(["llm-provider", "tools"] as const).map((category) =>
					api.GET("/api/connections", {
						params: { query: { category } },
						signal,
					}),
				),
			);
			if (!llms.data) throw new ProblemError(llms.error);
			if (!tools.data) throw new ProblemError(tools.error);
			return [...llms.data, ...tools.data];
		},
	});
}

/** Who would gain what, per agent and destination, were the policy's tabs `body`. */
export function useImpact(policy: string, body: PolicyIn) {
	return useQuery<Gain[]>({
		queryKey: ["policies", policy, "impact", body],
		queryFn: async ({ signal }) => {
			const { data, error } = await api.POST(
				"/api/policies/{policy_id}/impact",
				{ params: { path: { policy_id: policy } }, body, signal },
			);
			if (!data) throw new ProblemError(error);
			return data;
		},
	});
}

/** Save the cap's tabs; afterwards every check and LLM choice reads again. */
export function useSaveCap(policy: string) {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: async (body: PolicyIn) => {
			const { data, error } = await api.PUT("/api/policies/{policy_id}", {
				params: { path: { policy_id: policy } },
				body,
			});
			if (!data) throw new ProblemError(error);
			return data;
		},
		onSuccess: () =>
			Promise.all([
				queries.invalidateQueries({ queryKey: ["policies"] }),
				queries.invalidateQueries({ queryKey: agentKeys.all }),
			]),
	});
}
