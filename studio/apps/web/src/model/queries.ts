/**
 * Graphs, models, versions, the draft and publishing, through the engine.
 *
 * Every write returns the changed model, which is put straight into the cache,
 * so the board and the tables redraw without a second request. Every call
 * throws the engine's problem body on failure; show it with `problemMessage`.
 */
import type { components } from "@invana-studio/api-client";
import {
	type QueryClient,
	useMutation,
	useQueries,
	useQuery,
	useQueryClient,
} from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "@/app/session";

export type GraphInfo = components["schemas"]["GraphOut"];
export type ModelInfo = components["schemas"]["ModelOut"];
export type ModelSummary = components["schemas"]["ModelSummaryOut"];
export type Activity = components["schemas"]["Activity"];
export type Conformance = components["schemas"]["ConformanceOut"];
export type HistoryEvent = components["schemas"]["HistoryEventOut"];
export type DraftChange = components["schemas"]["DraftChangeOut"];
export type TypeChange = components["schemas"]["TypeChangeOut"];
export type HistoryAction = HistoryEvent["action"];
export type VersionContent = components["schemas"]["VersionContentOut"];
export type VersionInfo = components["schemas"]["VersionOut"];
export type NodeTypeInfo = components["schemas"]["NodeTypeOut"];
export type EdgeTypeInfo = components["schemas"]["EdgeTypeOut"];
export type Property = components["schemas"]["Property"];

/** A property with every field the engine defaults filled in, as a request body needs it. */
export function newProperty(
	partial: Partial<Property> & { name: string },
): Property {
	return {
		property: null,
		range: "string",
		values: [],
		key: false,
		required: false,
		unique: false,
		multivalued: false,
		index: "none",
		constraint: null,
		description: "",
		status: "approved",
		tags: [],
		...partial,
	};
}
export type Change = components["schemas"]["Change"];
export type DraftCheck = components["schemas"]["DraftCheck"];
export type Starter = components["schemas"]["Starter"];
export type Finding = components["schemas"]["Finding"];
export type IndexInfo = components["schemas"]["IndexInfo"];
export type ModelUsage = components["schemas"]["ModelUsage"];
export type ModelPerformance = components["schemas"]["ModelPerformance"];
export type ShapeTiming = components["schemas"]["ShapeTiming"];
export type Advice = components["schemas"]["Advice"];
export type TopCallers = components["schemas"]["TopCallers"];

async function unwrap<T>(
	call: Promise<{ data?: T; error?: unknown }>,
): Promise<T> {
	const { data, error } = await call;
	if (error !== undefined) throw error;
	return data as T;
}

export const modelKeys = {
	graphs: ["graphs"] as const,
	graph: (graph: string) => ["graphs", graph] as const,
	models: (graph: string) => ["graphs", graph, "models"] as const,
	model: (graph: string, model: string) =>
		["graphs", graph, "models", model] as const,
	global: (graph: string) => ["graphs", graph, "global-model"] as const,
	drift: (graph: string) => ["graphs", graph, "database"] as const,
	health: (
		graph: string,
		view: "usage" | "performance",
		model: string,
		days: number,
	) => ["graphs", graph, "models", model, view, days] as const,
	stitches: (graph: string) => ["graphs", graph, "stitches"] as const,
	worlds: (graph: string) => ["graphs", graph, "worlds"] as const,
	world: (graph: string, world: string) =>
		["graphs", graph, "worlds", world] as const,
};

const path = (graph: string, model?: string) => ({
	params: { path: { graph, model: model ?? "" } },
});

/** Put a changed model in the cache and mark the lists around it stale. */
function settle(queries: QueryClient, graph: string, model: ModelInfo) {
	queries.setQueryData(modelKeys.model(graph, model.name), model);
	// No draft left (published or discarded): drop its check, so the invalidations below do not ask for it (a 409).
	if (model.draft === null)
		queries.removeQueries({
			queryKey: [...modelKeys.model(graph, model.name), "check"],
		});
	void queries.invalidateQueries({ queryKey: modelKeys.models(graph) });
	void queries.invalidateQueries({ queryKey: modelKeys.global(graph) });
	void queries.invalidateQueries({ queryKey: modelKeys.graphs });
}

// ── graphs ──────────────────────────────────────────────────────────────────

export function useGraphs() {
	return useQuery({
		queryKey: modelKeys.graphs,
		queryFn: () => unwrap(api.GET("/api/graphs")),
	});
}

export function useGraph(graph: string) {
	return useQuery({
		queryKey: modelKeys.graph(graph),
		queryFn: () =>
			unwrap(api.GET("/api/graphs/{graph}", { params: { path: { graph } } })),
	});
}

export function useCreateGraph() {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: (body: {
			name: string;
			connection_id: string;
			description?: string;
		}) =>
			unwrap(api.POST("/api/graphs", { body: { description: "", ...body } })),
		onSuccess: () => {
			void queries.invalidateQueries({ queryKey: modelKeys.graphs });
			void queries.invalidateQueries({ queryKey: ["connections"] }); // the connection is no longer free
			void queries.invalidateQueries({ queryKey: ["me", "setup"] });
		},
	});
}

// ── models ──────────────────────────────────────────────────────────────────

export function useModels(graph: string) {
	return useQuery({
		queryKey: modelKeys.models(graph),
		queryFn: () => unwrap(api.GET("/api/graphs/{graph}/models", path(graph))),
	});
}

export function useModel(graph: string, model: string) {
	return useQuery({
		queryKey: modelKeys.model(graph, model),
		queryFn: () =>
			unwrap(api.GET("/api/graphs/{graph}/models/{model}", path(graph, model))),
	});
}

export function useGlobalModel(graph: string) {
	return useQuery({
		queryKey: modelKeys.global(graph),
		queryFn: () =>
			unwrap(api.GET("/api/graphs/{graph}/global-model", path(graph))),
		enabled: Boolean(graph),
	});
}

export function useStarters(graph: string) {
	return useQuery({
		queryKey: ["graphs", graph, "starters"],
		queryFn: () => unwrap(api.GET("/api/graphs/{graph}/starters", path(graph))),
	});
}

/** A new model: empty, from a starter, or from a file (LinkML or OWL, with the classes picked). */
export function useCreateModel(graph: string) {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: (
			input:
				| { from: "blank"; name: string; description: string; hue?: number }
				| { from: "starter"; starter: string }
				| {
						from: "file";
						format: ImportFormat;
						content: string;
						types: string[] | null;
						name: string | null;
				  },
		) => {
			if (input.from === "starter")
				return unwrap(
					api.POST("/api/graphs/{graph}/models/from-starter/{name}", {
						params: { path: { graph, name: input.starter } },
					}),
				);
			if (input.from === "file")
				return unwrap(
					api.POST("/api/graphs/{graph}/models/import", {
						...path(graph),
						body: {
							format: input.format,
							content: input.content,
							types: input.types,
							name: input.name,
							dry_run: false,
						},
					}),
				).then((out) => {
					if (!out.model) throw new Error("The import created no model.");
					return out.model;
				});
			return unwrap(
				api.POST("/api/graphs/{graph}/models", {
					...path(graph),
					body: {
						name: input.name,
						description: input.description,
						hue: input.hue,
					},
				}),
			);
		},
		onSuccess: (model) => settle(queries, graph, model),
	});
}

/**
 * A node type's icon, outside the draft: `PUT` a name of the type icon set, or clear it
 * (`null`) so the type draws the hexagon. It applies at once, so every board, World and
 * tree of the Graph is refetched.
 */
export function useSetTypeIcon(graph: string, model: string) {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: ({ key, icon }: { key: string; icon: string | null }) => {
			const params = { params: { path: { graph, model, key } } };
			return icon === null
				? unwrap(
						api.DELETE(
							"/api/graphs/{graph}/models/{model}/types/{key}/icon",
							params,
						),
					)
				: unwrap(
						api.PUT("/api/graphs/{graph}/models/{model}/types/{key}/icon", {
							...params,
							body: { icon },
						}),
					);
		},
		onSuccess: () =>
			void queries.invalidateQueries({ queryKey: modelKeys.graph(graph) }),
	});
}

/** A model's colour (its `hue`, 1 to 8), outside the draft; every place that draws the model is refetched. */
export function useSetModelHue(graph: string) {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: ({ model, hue }: { model: string; hue: number }) =>
			unwrap(
				api.PATCH("/api/graphs/{graph}/models/{model}", {
					...path(graph, model),
					body: { hue },
				}),
			),
		onSuccess: () =>
			void queries.invalidateQueries({ queryKey: modelKeys.graph(graph) }),
	});
}

export type FromData = components["schemas"]["FromDataOut"];
export type StitchInfo = components["schemas"]["StitchOut"];
export type StitchInput = components["schemas"]["StitchIn"];
export type StitchSuggestion =
	components["schemas"]["invana__backend__ontology__stitches__Suggestion"];

/** A new model drafted from picked labels; each choice comes back with a reason, shown once. */
export function useDraftFromData(graph: string) {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: (body: { name: string; labels: string[] }) =>
			unwrap(
				api.POST("/api/graphs/{graph}/models/draft-from-data", {
					...path(graph),
					body,
				}),
			),
		onSuccess: (drafted) => settle(queries, graph, drafted.model),
	});
}

/** What drafting a model from the data read and chose, kept on its v1. */
export type Drafted = components["schemas"]["Drafted"];

/** A model's drafted record; `not_found` when it was not drafted from the data. */
export function useDrafted(graph: string, model: string) {
	return useQuery({
		queryKey: [...modelKeys.model(graph, model), "drafted"],
		queryFn: () =>
			unwrap(
				api.GET(
					"/api/graphs/{graph}/models/{model}/drafted",
					path(graph, model),
				),
			),
	});
}

// ── versions ────────────────────────────────────────────────────────────────

export function useVersions(graph: string, model: string) {
	return useQuery({
		queryKey: [...modelKeys.model(graph, model), "versions"],
		queryFn: () =>
			unwrap(
				api.GET(
					"/api/graphs/{graph}/models/{model}/versions",
					path(graph, model),
				),
			),
	});
}

/** What changed from ``against`` (the version before, when left out) to ``number``. */
export function useVersionDiff(
	graph: string,
	model: string,
	number: number | null,
	against?: number,
) {
	return useQuery({
		queryKey: [...modelKeys.model(graph, model), "diff", number, against],
		enabled: number !== null,
		queryFn: () =>
			unwrap(
				api.GET("/api/graphs/{graph}/models/{model}/versions/{number}/diff", {
					params: {
						path: { graph, model, number: number ?? 1 },
						query: { against },
					},
				}),
			),
	});
}

/** A model's numbers for its page, all the engine's: records per type and in all, its stitches and the Worlds that see it. */
export function useModelCounts(graph: string, model: string, enabled = true) {
	return useQuery({
		enabled,
		queryKey: [...modelKeys.model(graph, model), "counts"],
		queryFn: () =>
			unwrap(
				api.GET(
					"/api/graphs/{graph}/models/{model}/counts",
					path(graph, model),
				),
			),
	});
}

/** The draft check's query, shared by {@link useDraftCheck} and the boards' staged marks. */
export const draftCheckQuery = (
	graph: string,
	model: string,
	enabled: boolean,
) => ({
	queryKey: [...modelKeys.model(graph, model), "check"],
	enabled,
	staleTime: 0,
	queryFn: () =>
		unwrap(
			api.GET(
				"/api/graphs/{graph}/models/{model}/draft/check",
				path(graph, model),
			),
		),
});

/** Each drafted model's staged changes, by model name — the draft check the model page also reads. */
export function useStagedByModel(
	graph: string,
	models: ModelInfo[],
): Map<string, Change[]> {
	const drafted = models.filter((m) => m.draft !== null);
	const checks = useQueries({
		queries: drafted.map((m) => draftCheckQuery(graph, m.name, true)),
	});
	const byModel = new Map<string, Change[]>();
	drafted.forEach((m, i) => {
		const staged = checks[i]?.data?.staged;
		if (staged) byModel.set(m.name, staged);
	});
	return byModel;
}

/** The draft's staged changes, its issues and the database changes publishing would make. */
export function useDraftCheck(graph: string, model: string, enabled: boolean) {
	return useQuery(draftCheckQuery(graph, model, enabled));
}

// ── the draft ───────────────────────────────────────────────────────────────

export type DraftEdit =
	| { op: "start"; from?: number }
	| { op: "discard" }
	| { op: "add-node"; body: components["schemas"]["NodeTypeIn"] }
	| {
			op: "change-node";
			key: string;
			body: components["schemas"]["NodeTypePatch"];
	  }
	| { op: "remove-node"; key: string }
	| { op: "add-edge"; body: components["schemas"]["EdgeTypeIn"] }
	| {
			op: "change-edge";
			key: string;
			body: components["schemas"]["EdgeTypePatch"];
	  }
	| { op: "remove-edge"; key: string }
	| { op: "publish"; note: string };

/** What goes with a node type deleted from the draft: its edge types, constraints and World settings, and the records it holds (null: not counted). */
export function useTypeDeleteImpact(
	graph: string,
	model: string,
	key: string | null,
	enabled: boolean,
) {
	return useQuery({
		queryKey: [...modelKeys.model(graph, model), "delete-impact", key],
		enabled: enabled && key !== null,
		staleTime: 0,
		queryFn: () =>
			unwrap(
				api.GET(
					"/api/graphs/{graph}/models/{model}/draft/node-types/{key}/delete-impact",
					{ params: { path: { graph, model, key: key ?? "" } } },
				),
			),
	});
}

/** Every change to a model's draft, and publishing it. */
export function useDraft(graph: string, model: string) {
	const queries = useQueryClient();
	const at = path(graph, model);
	const keyed = (key: string) => ({
		params: { path: { graph, model, key } },
	});
	return useMutation({
		mutationFn: async (edit: DraftEdit): Promise<ModelInfo | null> => {
			switch (edit.op) {
				case "start":
					return unwrap(
						api.POST("/api/graphs/{graph}/models/{model}/draft", {
							...at,
							params: { ...at.params, query: { from: edit.from } },
						}),
					);
				case "discard":
					await unwrap(
						api.DELETE("/api/graphs/{graph}/models/{model}/draft", at),
					);
					return null;
				case "add-node":
					return unwrap(
						api.POST("/api/graphs/{graph}/models/{model}/draft/node-types", {
							...at,
							body: edit.body,
						}),
					);
				case "change-node":
					return unwrap(
						api.PATCH(
							"/api/graphs/{graph}/models/{model}/draft/node-types/{key}",
							{ ...keyed(edit.key), body: edit.body },
						),
					);
				case "remove-node":
					return unwrap(
						api.DELETE(
							"/api/graphs/{graph}/models/{model}/draft/node-types/{key}",
							keyed(edit.key),
						),
					);
				case "add-edge":
					return unwrap(
						api.POST("/api/graphs/{graph}/models/{model}/draft/edge-types", {
							...at,
							body: edit.body,
						}),
					);
				case "change-edge":
					return unwrap(
						api.PATCH(
							"/api/graphs/{graph}/models/{model}/draft/edge-types/{key}",
							{ ...keyed(edit.key), body: edit.body },
						),
					);
				case "remove-edge":
					return unwrap(
						api.DELETE(
							"/api/graphs/{graph}/models/{model}/draft/edge-types/{key}",
							keyed(edit.key),
						),
					);
				case "publish":
					return unwrap(
						api.POST("/api/graphs/{graph}/models/{model}/publish", {
							...at,
							body: { note: edit.note },
						}),
					);
			}
		},
		onSuccess: (changed) => {
			if (changed) settle(queries, graph, changed);
			// A discard: the Graph's own counts (its drafts open) change too, and the Graph's key holds the model's.
			else void queries.invalidateQueries({ queryKey: modelKeys.graph(graph) });
			void queries.invalidateQueries({ queryKey: modelKeys.models(graph) });
			void queries.invalidateQueries({ queryKey: modelKeys.global(graph) });
		},
	});
}

export type ExportFormat = components["schemas"]["Format"];
export type ImportFormat = Exclude<ExportFormat, "shacl">;
export type ExportSyntax = components["schemas"]["Syntax"];
export type ImportPreview = components["schemas"]["ImportOut"];

/** What importing a file would make, created nothing: an empty `types` only lists an ontology's classes. */
export function useImportPreview(graph: string) {
	return useMutation({
		mutationFn: (body: {
			format: ImportFormat;
			content: string;
			types: string[] | null;
		}) =>
			unwrap(
				api.POST("/api/graphs/{graph}/models/import", {
					...path(graph),
					body: { ...body, dry_run: true },
				}),
			),
	});
}

/** One type of a version as LinkML text, for a type page's LinkML tab; `version` is the one drawn. */
export function useTypeLinkml(
	graph: string,
	model: string,
	type: string,
	version: number | undefined,
	enabled: boolean,
) {
	return useQuery({
		queryKey: [...modelKeys.model(graph, model), "linkml", type, version],
		enabled: enabled && version !== undefined,
		queryFn: async () => {
			const { data, error } = await api.GET(
				"/api/graphs/{graph}/models/{model}/export",
				{
					params: {
						path: { graph, model },
						query: { format: "linkml", type, version },
					},
					parseAs: "text",
				},
			);
			if (error !== undefined) throw error;
			return data as string;
		},
	});
}

/** Download a version in an exchange format; fetched with the session token. */
export async function downloadModel(
	graph: string,
	model: string,
	format: ExportFormat,
	syntax: ExportSyntax = "turtle",
	version?: number,
) {
	const { data, error, response } = await api.GET(
		"/api/graphs/{graph}/models/{model}/export",
		{
			params: { path: { graph, model }, query: { format, syntax, version } },
			parseAs: "text",
		},
	);
	if (error !== undefined) throw error;
	const name =
		/filename="([^"]+)"/.exec(
			response.headers.get("content-disposition") ?? "",
		)?.[1] ?? model;
	const url = URL.createObjectURL(
		new Blob([data as string], {
			type: response.headers.get("content-type") ?? "text/plain",
		}),
	);
	const link = document.createElement("a");
	link.href = url;
	link.download = name;
	link.click();
	URL.revokeObjectURL(url);
}

// ── drift ───────────────────────────────────────────────────────────────────

/**
 * Run drift on the Graph. The engine stores the counts as it answers, so the
 * Graph's and the models' badges are refetched with it.
 */
export function useDrift(graph: string, enabled = true) {
	const queries = useQueryClient();
	return useQuery({
		queryKey: modelKeys.drift(graph),
		enabled,
		staleTime: 0,
		queryFn: async () => {
			const drift = await unwrap(
				api.GET("/api/graphs/{graph}/database", path(graph)),
			);
			// Exact: the drift query sits under the Graph's key, and invalidating by prefix would rerun it forever.
			void queries.invalidateQueries({
				queryKey: modelKeys.graph(graph),
				exact: true,
			});
			void queries.invalidateQueries({
				queryKey: modelKeys.models(graph),
				exact: true,
			});
			return drift;
		},
	});
}

// ── deleting ────────────────────────────────────────────────────────────────

export type DeleteImpact = components["schemas"]["DeleteImpact"];

/** What a ⋯ Delete deletes: the Graph, one of its models or one of its Worlds. */
export type DeleteTarget =
	| { kind: "graph" }
	| { kind: "model"; name: string }
	| { kind: "world"; name: string };

/** What deleting ``target`` would take and what blocks it; read while the dialog is open. */
export function useDeleteImpact(
	graph: string,
	target: DeleteTarget,
	enabled: boolean,
) {
	const name = target.kind === "graph" ? "" : target.name;
	return useQuery({
		queryKey: [...modelKeys.graph(graph), "delete-impact", target.kind, name],
		enabled,
		staleTime: 0,
		queryFn: () => {
			if (target.kind === "model")
				return unwrap(
					api.GET(
						"/api/graphs/{graph}/models/{model}/delete-impact",
						path(graph, name),
					),
				);
			if (target.kind === "world")
				return unwrap(
					api.GET("/api/graphs/{graph}/worlds/{world}/delete-impact", {
						params: { path: { graph, world: name } },
					}),
				);
			return unwrap(
				api.GET("/api/graphs/{graph}/delete-impact", {
					params: { path: { graph } },
				}),
			);
		},
	});
}

/**
 * Delete ``target``: the Graph with everything in it (the database's own data
 * stays), a model with its versions, stitches and loads, or a World. The
 * engine refuses while anything still uses it.
 */
export function useDeleteTarget(graph: string, target: DeleteTarget) {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: async () => {
			if (target.kind === "model")
				return unwrap(
					api.DELETE(
						"/api/graphs/{graph}/models/{model}",
						path(graph, target.name),
					),
				);
			if (target.kind === "world")
				return unwrap(
					api.DELETE("/api/graphs/{graph}/worlds/{world}", {
						params: { path: { graph, world: target.name } },
					}),
				);
			return unwrap(
				api.DELETE("/api/graphs/{graph}", { params: { path: { graph } } }),
			);
		},
		onSuccess: () => {
			if (target.kind === "graph") {
				queries.removeQueries({ queryKey: modelKeys.graph(graph) });
			} else if (target.kind === "model") {
				queries.removeQueries({
					queryKey: modelKeys.model(graph, target.name),
				});
				void queries.invalidateQueries({ queryKey: modelKeys.models(graph) });
				void queries.invalidateQueries({ queryKey: modelKeys.global(graph) });
			} else {
				queries.removeQueries({
					queryKey: modelKeys.world(graph, target.name),
				});
				void queries.invalidateQueries({ queryKey: modelKeys.worlds(graph) });
			}
			void queries.invalidateQueries({ queryKey: modelKeys.graphs });
		},
	});
}

// ── health ──────────────────────────────────────────────────────────────────

/** The Graph's conformance: every rule's last count, each type's sum and the Graph's total, as the engine stored them. */
export function useConformance(graph: string, enabled = true) {
	return useQuery({
		queryKey: [...modelKeys.graph(graph), "conformance"],
		enabled,
		queryFn: () =>
			unwrap(api.GET("/api/graphs/{graph}/conformance", path(graph))),
	});
}

/** Count every rule again; the Graph's counts, its day and Health refetch with it. */
export function useCheckConformance(graph: string) {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: () =>
			unwrap(api.POST("/api/graphs/{graph}/conformance", path(graph))),
		onSuccess: (answer) => {
			queries.setQueryData([...modelKeys.graph(graph), "conformance"], answer);
			void queries.invalidateQueries({ queryKey: modelKeys.graph(graph) });
		},
	});
}

/** The Graph's last ``days`` days, or one model's: each day and the window's totals, as the engine counted them. */
export function useActivity(graph: string, days: number, model?: string) {
	return useQuery({
		queryKey: [...modelKeys.graph(graph), "activity", days, model ?? ""],
		queryFn: () =>
			unwrap(
				api.GET("/api/graphs/{graph}/activity", {
					params: { path: { graph }, query: { days, model } },
				}),
			),
	});
}

/** What History filters by: the engine's actions, and the model an event names. */
export interface HistoryFilter {
	action?: HistoryAction[];
	model?: string;
}

/** One page of the Graph's changes, newest first; ``until`` pins later pages where the first left them. */
export function useHistory(
	graph: string,
	filter: HistoryFilter,
	offset: number,
	until: string | undefined,
	limit = 50,
) {
	return useQuery({
		queryKey: [
			...modelKeys.graph(graph),
			"history",
			filter,
			offset,
			until ?? "",
			limit,
		],
		queryFn: () =>
			unwrap(
				api.GET("/api/graphs/{graph}/history", {
					params: {
						path: { graph },
						query: { ...filter, offset, until, limit },
					},
				}),
			),
	});
}

/** Download the Graph's history as CSV, with the filters the list has; fetched with the session token. */
export async function downloadHistory(graph: string, filter: HistoryFilter) {
	const { data, error, response } = await api.GET(
		"/api/graphs/{graph}/history.csv",
		{ params: { path: { graph }, query: filter }, parseAs: "text" },
	);
	if (error !== undefined) throw error;
	const name =
		/filename="([^"]+)"/.exec(
			response.headers.get("content-disposition") ?? "",
		)?.[1] ?? `${graph}-history.csv`;
	const url = URL.createObjectURL(
		new Blob([data as string], { type: "text/csv" }),
	);
	const link = document.createElement("a");
	link.href = url;
	link.download = name;
	link.click();
	URL.revokeObjectURL(url);
}

/** A version's edits, oldest first, each with who made it; the draft's are what a publish would make. */
export function useVersionChanges(
	graph: string,
	model: string,
	number: number | null,
	enabled = true,
) {
	return useQuery({
		queryKey: [...modelKeys.model(graph, model), "changes", number],
		enabled: enabled && number !== null,
		staleTime: 0,
		queryFn: () =>
			unwrap(
				api.GET(
					"/api/graphs/{graph}/models/{model}/versions/{number}/changes",
					{
						params: { path: { graph, model, number: number ?? 1 } },
					},
				),
			),
	});
}

/** A type's edits across the model's versions, newest first. */
export function useTypeHistory(graph: string, model: string, key: string) {
	return useQuery({
		queryKey: [...modelKeys.model(graph, model), "type-history", key],
		queryFn: () =>
			unwrap(
				api.GET("/api/graphs/{graph}/models/{model}/types/{key}/history", {
					params: { path: { graph, model, key } },
				}),
			),
	});
}

/** Each model's queries over the last ``days``: the Health tree's counts. */
export function useGraphUsage(graph: string, days = 30, enabled = true) {
	return useQuery({
		queryKey: [...modelKeys.graph(graph), "usage", days],
		enabled,
		queryFn: () =>
			unwrap(
				api.GET("/api/graphs/{graph}/usage", {
					params: { path: { graph }, query: { days } },
				}),
			),
	});
}

/** A model's Usage over the last ``days``, counted by the engine from the query log. */
export function useModelUsage(graph: string, model: string, days: number) {
	return useQuery({
		queryKey: modelKeys.health(graph, "usage", model, days),
		enabled: model !== "",
		queryFn: () =>
			unwrap(
				api.GET("/api/graphs/{graph}/models/{model}/usage", {
					params: { path: { graph, model }, query: { days } },
				}),
			),
	});
}

/** A model's Performance over the last ``days``: percentiles, errors and each query shape with its advice. */
export function useModelPerformance(
	graph: string,
	model: string,
	days: number,
) {
	return useQuery({
		queryKey: modelKeys.health(graph, "performance", model, days),
		enabled: model !== "",
		queryFn: () =>
			unwrap(
				api.GET("/api/graphs/{graph}/models/{model}/performance", {
					params: { path: { graph, model }, query: { days } },
				}),
			),
	});
}

// ── stitches ────────────────────────────────────────────────────────────────

export function useStitches(graph: string) {
	return useQuery({
		queryKey: modelKeys.stitches(graph),
		queryFn: () => unwrap(api.GET("/api/graphs/{graph}/stitches", path(graph))),
	});
}

/** Anchors the data suggests; reads values from the database, so only when asked. */
export function useStitchSuggestions(graph: string, enabled: boolean) {
	return useQuery({
		queryKey: [...modelKeys.stitches(graph), "suggestions"],
		enabled,
		queryFn: () =>
			unwrap(api.GET("/api/graphs/{graph}/stitches/suggestions", path(graph))),
	});
}

/** The anchors the data suggests for one model (a never-published model is read by its draft's types). */
export function useModelStitchSuggestions(
	graph: string,
	model: string,
	enabled: boolean,
) {
	return useQuery({
		queryKey: [...modelKeys.stitches(graph), "suggestions", model],
		enabled,
		queryFn: () =>
			unwrap(
				api.GET("/api/graphs/{graph}/stitches/suggestions", {
					params: { path: { graph }, query: { model } },
				}),
			),
	});
}

/** What a stitch would join, before it is declared. */
export function useStitchCheck(graph: string) {
	return useMutation({
		mutationFn: (body: StitchInput) =>
			unwrap(
				api.POST("/api/graphs/{graph}/stitches/check", {
					...path(graph),
					body,
				}),
			),
	});
}

/** Whether the data has an edge type between two of a model's node types, read from a sample. */
export function useEdgeTypeCheck(graph: string, model: string) {
	return useMutation({
		mutationFn: (body: components["schemas"]["EdgeTypeCheckIn"]) =>
			unwrap(
				api.POST("/api/graphs/{graph}/models/{model}/draft/edge-types/check", {
					...path(graph, model),
					body,
				}),
			),
	});
}

export type StitchEdit =
	| { op: "declare"; body: StitchInput }
	| { op: "change"; id: string; body: { name?: string; crossable?: boolean } }
	| { op: "delete"; id: string };

/** Declare, change or delete a stitch; the list and the board refetch. */
export function useStitch(graph: string) {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: async (edit: StitchEdit) => {
			const at = (id: string) => ({
				params: { path: { graph, stitch_id: id } },
			});
			if (edit.op === "declare")
				return unwrap(
					api.POST("/api/graphs/{graph}/stitches", {
						...path(graph),
						body: edit.body,
					}),
				);
			if (edit.op === "change")
				return unwrap(
					api.PATCH("/api/graphs/{graph}/stitches/{stitch_id}", {
						...at(edit.id),
						body: edit.body,
					}),
				);
			await unwrap(
				api.DELETE("/api/graphs/{graph}/stitches/{stitch_id}", at(edit.id)),
			);
			return null;
		},
		onSuccess: () => {
			void queries.invalidateQueries({ queryKey: modelKeys.stitches(graph) });
			void queries.invalidateQueries({ queryKey: modelKeys.global(graph) });
		},
	});
}

// ── worlds ──────────────────────────────────────────────────────────────────

export type WorldSummary = components["schemas"]["WorldSummary"];
export type WorldInfo = components["schemas"]["WorldOut"];
export type WorldInput = components["schemas"]["WorldIn"];
export type WorldPatch = components["schemas"]["WorldPatch"];
export type WorldField = components["schemas"]["FieldIn"];
export type FieldCandidates = components["schemas"]["Candidates"];

/** Per type of ``models``: the properties each time and geo field may read, and the suggested pick. */
export function useFieldCandidates(graph: string, models: string[]) {
	return useQuery({
		queryKey: [
			...modelKeys.worlds(graph),
			"field-candidates",
			models.join(","),
		],
		enabled: models.length > 0,
		queryFn: () =>
			unwrap(
				api.GET("/api/graphs/{graph}/worlds/field-candidates", {
					params: { path: { graph }, query: { models: models.join(",") } },
				}),
			),
	});
}

/** The Graph's Worlds, for its owner. */
export function useWorlds(graph: string) {
	return useQuery({
		queryKey: modelKeys.worlds(graph),
		queryFn: () => unwrap(api.GET("/api/graphs/{graph}/worlds", path(graph))),
	});
}

/** A World with its Lens: the global model as it sees it, and the counts. Off for the default World, which is not stored. */
export function useWorld(graph: string, world: string, enabled = true) {
	return useQuery({
		queryKey: modelKeys.world(graph, world),
		enabled,
		queryFn: () =>
			unwrap(
				api.GET("/api/graphs/{graph}/worlds/{world}", {
					params: { path: { graph, world } },
				}),
			),
	});
}

export type WorldPreview = components["schemas"]["WorldPreview"];

/** What a World as drafted would hold, counted by the engine once the draft has settled; nothing is saved. */
export function useWorldPreview(graph: string, draft: WorldInput) {
	const typed = JSON.stringify(draft);
	const [settled, setSettled] = useState(typed);
	useEffect(() => {
		const timer = setTimeout(() => setSettled(typed), 400);
		return () => clearTimeout(timer);
	}, [typed]);
	return useQuery({
		queryKey: [...modelKeys.worlds(graph), "preview", settled],
		enabled: draft.models.length > 0,
		retry: false,
		queryFn: () =>
			unwrap(
				api.POST("/api/graphs/{graph}/worlds/preview", {
					...path(graph),
					body: JSON.parse(settled) as WorldInput,
				}),
			),
	});
}

export type WorldEdit =
	| { op: "create"; body: WorldInput }
	| { op: "change"; world: string; body: WorldPatch }
	| { op: "delete"; world: string };

/** Create, change or delete a World; the list and the World refetch. */
export function useWorldEdit(graph: string) {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: async (edit: WorldEdit) => {
			if (edit.op === "create")
				return unwrap(
					api.POST("/api/graphs/{graph}/worlds", {
						...path(graph),
						body: edit.body,
					}),
				);
			const at = { params: { path: { graph, world: edit.world } } };
			if (edit.op === "change")
				return unwrap(
					api.PATCH("/api/graphs/{graph}/worlds/{world}", {
						...at,
						body: edit.body,
					}),
				);
			await unwrap(api.DELETE("/api/graphs/{graph}/worlds/{world}", at));
			return null;
		},
		onSuccess: () =>
			void queries.invalidateQueries({ queryKey: modelKeys.worlds(graph) }),
	});
}

// ── tags ────────────────────────────────────────────────────────────────────

export type Status = components["schemas"]["Status"];

/** Each tag in the active versions, with how many properties it reaches: the tags a tag field offers. */
export function useTags(graph: string) {
	return useQuery({
		queryKey: [...modelKeys.graph(graph), "tags"],
		queryFn: () => unwrap(api.GET("/api/graphs/{graph}/tags", path(graph))),
	});
}
