/**
 * The person's conversations across every Graph, as the engine counts them, and
 * deleting one. A conversation's trace is read with `useAssistantSession`.
 */

import { type components, problemMessage } from "@invana-studio/api-client";
import {
	keepPreviousData,
	useMutation,
	useQuery,
	useQueryClient,
} from "@tanstack/react-query";
import { api } from "@/app/session";
import { assistantKeys } from "@/assistant/queries";

export const PAGE_SIZE = 12;

export interface ConversationFilters {
	q: string;
	graph: string;
	llm: string;
	state: "" | "running" | "answered" | "stopped";
	failed: boolean;
	page: number;
}

export const conversationKeys = {
	list: (f: ConversationFilters) => ["assistant", "conversations", f] as const,
};

/** One page of the person's conversations, filtered and counted by the engine. */
export function useConversations(f: ConversationFilters) {
	return useQuery<components["schemas"]["SessionPage"]>({
		queryKey: conversationKeys.list(f),
		placeholderData: keepPreviousData,
		// A running turn changes what the list says: read it again while one runs.
		refetchInterval: (query) =>
			query.state.data?.sessions.some((s) => s.state === "running")
				? 3000
				: false,
		queryFn: async ({ signal }) => {
			const { data, error } = await api.GET("/api/assistant/sessions", {
				params: {
					query: {
						q: f.q || undefined,
						graph: f.graph || undefined,
						llm: f.llm || undefined,
						state: f.state || undefined,
						failed: f.failed || undefined,
						offset: f.page * PAGE_SIZE,
						limit: PAGE_SIZE,
					},
				},
				signal,
			});
			if (error || !data) throw new Error(problemMessage(error));
			return data;
		},
	});
}

/**
 * Delete a conversation: its turns and proposals go with it. Everything of the assistant is read again, so a board
 * whose conversation it was no longer shows what was said or its approval cards.
 */
export function useDeleteConversation() {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: async (id: string) => {
			const { error } = await api.DELETE(
				"/api/assistant/sessions/{session_id}",
				{
					params: { path: { session_id: id } },
				},
			);
			if (error) throw new Error(problemMessage(error));
		},
		onSuccess: () => queries.invalidateQueries({ queryKey: assistantKeys.all }),
	});
}
