/**
 * A person's assistant preferences over the install's defaults: what the engine
 * keeps for them and what it would use without. Studio shows `value`, `default`,
 * `min`, `max` and `overridden` as the engine sends them and derives nothing.
 */

import { problemMessage } from "@invana-studio/api-client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/app/session";

/** `-1` keeps conversations for ever. */
export const FOREVER = -1;

export const preferencesKey = ["assistant", "preferences"] as const;

export function useAssistantPreferences() {
	return useQuery({
		queryKey: preferencesKey,
		queryFn: async () => {
			const { data, error } = await api.GET("/api/assistant/preferences");
			if (error || !data) throw new Error(problemMessage(error));
			return data;
		},
	});
}

export type PreferenceKey = "max_tokens" | "max_steps" | "keep_days";

/** Set one preference, or `null` for the install default; a key left out stays. */
export function useSetPreference() {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: async (change: {
			key: PreferenceKey;
			value: number | null;
		}) => {
			const { data, error } = await api.PUT("/api/assistant/preferences", {
				body: { [change.key]: change.value },
			});
			if (error || !data) throw new Error(problemMessage(error));
			return data;
		},
		onSuccess: (data) => queries.setQueryData(preferencesKey, data),
	});
}

/** `7 days`, `1 year`, `for ever`. */
export function keepLabel(days: number): string {
	if (days === FOREVER) return "for ever";
	if (days % 365 === 0) return days === 365 ? "1 year" : `${days / 365} years`;
	return `${days} days`;
}

/** `Kept 90 days after the last turn.`, `Kept for ever.` */
export function keptLine(days: number): string {
	return days === FOREVER
		? "Kept for ever."
		: `Kept ${keepLabel(days)} after the last turn.`;
}
