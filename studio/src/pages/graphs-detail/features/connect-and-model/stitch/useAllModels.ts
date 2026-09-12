/**
 * The all models fan-out (stitch-models.md ST16).
 *
 * One read of the models list, one of each model's **active version**, one of
 * `…/model-links` — and nothing of `…/global-model`, whose `GlobalType` carries
 * no endpoints. Everything the canvas needs to draw a crossing is already on
 * these payloads: an edge type names its source and target types, a link names
 * both versions and both types. So the drawn surface needs no engine change,
 * and ST6 stands — the global-model *page* is still stated, not drawn.
 *
 * The **introspected** model is excluded. The physical mirror is what the
 * database happens to hold, not a domain anyone authored, and drawing it beside
 * the models would put a territory on the canvas nobody can stitch (spec.md §2).
 */

import { useModelLinksQuery, useModelsQuery } from "@/hooks/queries/useModels";
import {
	type ModelFrame,
	hueForIndex,
} from "@/pages/graphs-detail/features/connect-and-model/stitch/allModels";
import { modelsApi } from "@/services/api/models";
import type { ModelLink } from "@/types/models";
import { useQueries } from "@tanstack/react-query";
import { useMemo } from "react";

export interface AllModelsResult {
	frames: ModelFrame[];
	links: ModelLink[];
	/** Models that exist but have never published — drawn as empty frames (ST18). */
	unpublished: number;
	isLoading: boolean;
	isError: boolean;
	error: unknown;
}

export function useAllModels(
	username?: string,
	graphSlug?: string,
): AllModelsResult {
	const models = useModelsQuery(username, graphSlug);
	const links = useModelLinksQuery(username, graphSlug);

	// Authored domains only. Order is the list's order, so a model keeps its hue
	// across a refetch — a colour that moves is a colour that means nothing (ST17).
	const domains = useMemo(
		() => (models.data ?? []).filter((m) => m.origin !== "introspected"),
		[models.data],
	);

	const versions = useQueries({
		queries: domains
			.filter((m) => m.active_version)
			.map((model) => ({
				queryKey: ["models", username, graphSlug, model.id, "active-version"],
				queryFn: () =>
					modelsApi.getActiveVersion(
						username as string,
						graphSlug as string,
						model.id,
					),
			})),
	});

	// `useQueries` is indexed by the *published* subset, so the two lists are
	// walked with their own cursor rather than a shared index.
	const frames = useMemo(() => {
		let cursor = 0;
		return domains.map((model, i): ModelFrame => {
			const hue = hueForIndex(i);
			if (!model.active_version) {
				return {
					modelId: model.id,
					name: model.name,
					description: model.description,
					versionId: null,
					versionLabel: null,
					hue,
					nodeTypes: [],
					edgeTypes: [],
				};
			}
			const version = versions[cursor]?.data;
			cursor += 1;
			return {
				modelId: model.id,
				name: model.name,
				description: model.description,
				versionId: model.active_version.id,
				versionLabel: model.active_version.version,
				hue,
				nodeTypes: version?.node_types ?? [],
				edgeTypes: version?.edge_types ?? [],
			};
		});
	}, [domains, versions]);

	const versionsLoading = versions.some((v) => v.isLoading);
	const versionsError = versions.find((v) => v.isError);

	return {
		frames,
		links: links.data ?? [],
		unpublished: domains.filter((m) => !m.active_version).length,
		isLoading: models.isLoading || links.isLoading || versionsLoading,
		isError: models.isError || links.isError || !!versionsError,
		error: models.error ?? links.error ?? versionsError?.error,
	};
}
