/**
 * Graph Data through the engine: a type's records, one record and its history,
 * and the loads that write them, with Upload's steps, Fix values, Add by hand
 * and Undo.
 *
 * Every number shown comes from the engine; a running load is polled until it
 * settles. Every call throws the engine's problem body on failure; show it with
 * `problemMessage`. Downloads go through the client, so they carry the session.
 */
import type { components } from "@invana-studio/api-client";
import {
	keepPreviousData,
	useMutation,
	useQueries,
	useQuery,
	useQueryClient,
} from "@tanstack/react-query";
import { api } from "@/app/session";

type S = components["schemas"];
export type LoadView = S["LoadView"];
export type LoadState = S["LoadState"];
export type Mapping = S["Mapping"];
export type LoadPreview = S["LoadPreview"];
export type MergePreview = S["MergePreview"];
export type PreviewRefusal = S["invana__backend__graphdata__check__Refusal"];
export type UndoPreview = S["UndoPreview"];
export type RecordPage = S["RecordPage"];
export type RecordInfo = S["Record"];
export type RecordEvent = S["RecordEvent"];
export type TypeCount = S["TypeCount"];
export type EdgeTypeCount = S["EdgeTypeCount"];
export type ChangeRow = S["ChangeRow"];
export type RefusalRow = S["RefusalRow"];
export type StorageInfo = S["StorageOut"];
export type HandRow = S["HandRow"];

const POLL_MS = 1000;

async function unwrap<T>(
	call: Promise<{ data?: T; error?: unknown }>,
): Promise<T> {
	const { data, error } = await call;
	if (error !== undefined) throw error;
	return data as T;
}

export const dataKeys = {
	all: (graph: string) => ["graphs", graph, "data"] as const,
	counts: (graph: string) => ["graphs", graph, "data", "counts"] as const,
	edgeCounts: (graph: string, world: string) =>
		["graphs", graph, "data", "edge-counts", world] as const,
	records: (graph: string, model: string, type: string, page: object) =>
		["graphs", graph, "data", "records", model, type, page] as const,
	record: (graph: string, model: string, type: string, key: string) =>
		["graphs", graph, "data", "record", model, type, key] as const,
	history: (graph: string, model: string, type: string, key: string) =>
		["graphs", graph, "data", "history", model, type, key] as const,
	loads: (graph: string) => ["graphs", graph, "data", "loads"] as const,
	load: (graph: string, id: string) =>
		["graphs", graph, "data", "loads", id] as const,
	storage: ["storage"] as const,
};

const at = (graph: string) => ({ graph });
const loadAt = (graph: string, id: string) => ({ graph, load_id: id });

// ── records ─────────────────────────────────────────────────────────────────

/** How many records each node type holds, counted by the engine; in `world` when given. */
export function useRecordCounts(graph: string, world?: string) {
	return useQuery({
		queryKey: world
			? [...dataKeys.counts(graph), world]
			: dataKeys.counts(graph),
		queryFn: () =>
			unwrap(
				api.GET("/api/graphs/{graph}/records/counts", {
					params: { path: at(graph), query: world ? { world } : {} },
				}),
			),
	});
}

/** How many edges each edge type holds inside `world`, its ends by node type name, for Explore's Model explorer. */
export function useEdgeCounts(graph: string, world: string | undefined) {
	return useQuery({
		queryKey: dataKeys.edgeCounts(graph, world ?? ""),
		queryFn: () =>
			unwrap(
				api.GET("/api/graphs/{graph}/edges/counts", {
					params: { path: at(graph), query: world ? { world } : {} },
				}),
			),
		enabled: !!world,
	});
}

export interface RecordQuery {
	q?: string;
	where?: string[];
	after?: string;
	before?: string;
}

/** A page of a type's records; the last page stays on screen while the next loads. */
export function useRecords(
	graph: string,
	model: string,
	type: string,
	page: RecordQuery,
) {
	return useQuery({
		queryKey: dataKeys.records(graph, model, type, page),
		queryFn: () =>
			unwrap(
				api.GET("/api/graphs/{graph}/models/{model}/types/{type}/records", {
					params: {
						path: { graph, model, type },
						query: { ...page, limit: 50 },
					},
				}),
			),
		placeholderData: keepPreviousData,
	});
}

export function useRecord(
	graph: string,
	model: string,
	type: string,
	key: string,
) {
	return useQuery({
		queryKey: dataKeys.record(graph, model, type, key),
		queryFn: () =>
			unwrap(
				api.GET(
					"/api/graphs/{graph}/models/{model}/types/{type}/records/{key}",
					{
						params: { path: { graph, model, type, key } },
					},
				),
			),
	});
}

/** Several records by key, each read as `useRecord` reads it; for Fix values on picked rows. */
export function useRecordsByKey(
	graph: string,
	model: string,
	type: string,
	keys: string[],
) {
	return useQueries({
		queries: keys.map((key) => ({
			queryKey: dataKeys.record(graph, model, type, key),
			queryFn: () =>
				unwrap(
					api.GET(
						"/api/graphs/{graph}/models/{model}/types/{type}/records/{key}",
						{ params: { path: { graph, model, type, key } } },
					),
				),
		})),
	});
}

export function useRecordHistory(
	graph: string,
	model: string,
	type: string,
	key: string,
) {
	return useQuery({
		queryKey: dataKeys.history(graph, model, type, key),
		queryFn: () =>
			unwrap(
				api.GET(
					"/api/graphs/{graph}/models/{model}/types/{type}/records/{key}/history",
					{ params: { path: { graph, model, type, key } } },
				),
			),
	});
}

// ── loads ───────────────────────────────────────────────────────────────────

export interface LoadFilters {
	model?: string;
	type?: string;
	by?: string;
	state?: LoadState;
	/** Part of the file's or the source's name. */
	q?: string;
	after?: string;
}

export function useLoads(graph: string, filters: LoadFilters) {
	return useQuery({
		queryKey: [...dataKeys.loads(graph), "list", filters],
		queryFn: () =>
			unwrap(
				api.GET("/api/graphs/{graph}/loads", {
					params: { path: at(graph), query: filters },
				}),
			),
		placeholderData: keepPreviousData,
	});
}

/** How many loads the Graph has, by model and state; polled while one runs. */
export function useLoadCounts(graph: string) {
	return useQuery({
		queryKey: [...dataKeys.loads(graph), "counts"],
		queryFn: () =>
			unwrap(
				api.GET("/api/graphs/{graph}/loads/counts", {
					params: { path: at(graph) },
				}),
			),
		refetchInterval: (q) => (q.state.data?.by_state.running ? 3000 : false),
	});
}

/** The Loads tiles: what loads made since `since` did; the engine's last seven days when left out. */
export function useLoadsSummary(graph: string, since?: string) {
	return useQuery({
		queryKey: [...dataKeys.loads(graph), "summary", since],
		queryFn: () =>
			unwrap(
				api.GET("/api/graphs/{graph}/loads/summary", {
					params: { path: at(graph), query: since ? { since } : {} },
				}),
			),
	});
}

/** One load, polled while it runs; when it settles, what reads its records is marked stale. */
export function useLoad(graph: string, id: string) {
	const queries = useQueryClient();
	return useQuery({
		queryKey: dataKeys.load(graph, id),
		queryFn: async () => {
			const load = await unwrap(
				api.GET("/api/graphs/{graph}/loads/{load_id}", {
					params: { path: loadAt(graph, id) },
				}),
			);
			// Settled: everything Graph Data read is stale, this load's own changes, refusals and
			// undo preview among them (read while it ran); only this query itself is left alone.
			if (load.state !== "running")
				void queries.invalidateQueries({
					queryKey: dataKeys.all(graph),
					predicate: (q) => !(q.queryKey.length === 5 && q.queryKey[4] === id),
				});
			return load;
		},
		refetchInterval: (q) =>
			q.state.data?.state === "running" ? POLL_MS : false,
	});
}

/** What a load's Changes tab narrows to: a record key, a kind of change, a property. */
export interface ChangeFilter {
	q?: string;
	kind?: "created" | "updated" | "removed" | "restored";
	property?: string;
}

export function useLoadChanges(
	graph: string,
	id: string,
	after?: number,
	filter: ChangeFilter = {},
) {
	return useQuery({
		queryKey: [...dataKeys.load(graph, id), "changes", after, filter],
		queryFn: () =>
			unwrap(
				api.GET("/api/graphs/{graph}/loads/{load_id}/changes", {
					params: {
						path: loadAt(graph, id),
						query: {
							after,
							q: filter.q || undefined,
							kind: filter.kind,
							property: filter.property,
						},
					},
				}),
			),
		placeholderData: keepPreviousData,
	});
}

export function useLoadRefusals(graph: string, id: string, after?: number) {
	return useQuery({
		queryKey: [...dataKeys.load(graph, id), "refusals", after],
		queryFn: () =>
			unwrap(
				api.GET("/api/graphs/{graph}/loads/{load_id}/refusals", {
					params: { path: loadAt(graph, id), query: { after } },
				}),
			),
		placeholderData: keepPreviousData,
	});
}

/** What Undo would do, read against the graph now; only asked for a load that can be undone. */
export function useUndoPreview(graph: string, id: string, enabled: boolean) {
	return useQuery({
		queryKey: [...dataKeys.load(graph, id), "undo"],
		queryFn: () =>
			unwrap(
				api.GET("/api/graphs/{graph}/loads/{load_id}/undo/preview", {
					params: { path: loadAt(graph, id) },
				}),
			),
		enabled,
		retry: false,
	});
}

/** Undo a load; answers with the undo load, running. */
export function useUndo(graph: string) {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: (id: string) =>
			unwrap(
				api.POST("/api/graphs/{graph}/loads/{load_id}/undo", {
					params: { path: loadAt(graph, id) },
				}),
			),
		onSuccess: () =>
			void queries.invalidateQueries({ queryKey: dataKeys.loads(graph) }),
	});
}

// ── Upload's steps ──────────────────────────────────────────────────────────

/** Send a file to the engine as a draft load into a type; answers with its suggested mapping. */
export function useUpload(graph: string) {
	return useMutation({
		mutationFn: ({
			file,
			model,
			type,
		}: {
			file: File;
			model: string;
			type: string;
		}) =>
			unwrap(
				api.POST("/api/graphs/{graph}/loads/upload", {
					params: {
						path: at(graph),
						query: { model, type, name: file.name },
					},
					body: file as unknown as string,
					bodySerializer: (body: unknown) => body as BodyInit,
					headers: { "Content-Type": "application/octet-stream" },
				}),
			),
	});
}

/** A draft load of a connection's dataset into a type; answers with its suggested mapping. Nothing in the source changes. */
export function useLoadFromDataset(graph: string) {
	return useMutation({
		mutationFn: (body: {
			model: string;
			type: string;
			source: { connection: string; dataset: string };
		}) =>
			unwrap(
				api.POST("/api/graphs/{graph}/loads", {
					params: { path: at(graph) },
					body: { ...body, mapping: null },
				}),
			),
	});
}

// ── by hand ─────────────────────────────────────────────────────────────────

/** A draft load of rows typed by hand: `fix` updates records that exist, `add` creates new ones. */
export function useHandLoad(graph: string, how: "fix" | "add") {
	return useMutation({
		mutationFn: ({
			model,
			type,
			rows,
			note,
		}: {
			model: string;
			type: string;
			rows: HandRow[];
			note?: string;
		}) =>
			unwrap(
				how === "fix"
					? api.POST(
							"/api/graphs/{graph}/models/{model}/types/{type}/records/fix",
							{
								params: { path: { graph, model, type } },
								body: { rows, note: note || null },
							},
						)
					: api.POST(
							"/api/graphs/{graph}/models/{model}/types/{type}/records/add",
							{
								params: { path: { graph, model, type } },
								body: { rows, note: note || null },
							},
						),
			),
	});
}

export function useMapLoad(graph: string) {
	return useMutation({
		mutationFn: ({ id, mapping }: { id: string; mapping: Mapping }) =>
			unwrap(
				api.PATCH("/api/graphs/{graph}/loads/{load_id}", {
					params: { path: loadAt(graph, id) },
					body: { mapping },
				}),
			),
	});
}

function previewOf(graph: string, id: string) {
	return unwrap(
		api.POST("/api/graphs/{graph}/loads/{load_id}/preview", {
			params: { path: loadAt(graph, id) },
		}),
	);
}

/** Preview a file, dataset, fix or add load; the engine answers a `LoadPreview` for each. */
export function usePreviewLoad(graph: string) {
	return useMutation({
		mutationFn: async (id: string) =>
			(await previewOf(graph, id)) as LoadPreview,
	});
}

/** Preview a merge; the engine answers a `MergePreview` for one. */
export function usePreviewMerge(graph: string) {
	return useMutation({
		mutationFn: async (id: string) =>
			(await previewOf(graph, id)) as MergePreview,
	});
}

/** A draft merge: `from` folded into `into`, `keep` naming whose value each property keeps. */
export function useMergeRecords(graph: string) {
	return useMutation({
		mutationFn: ({
			model,
			type,
			...body
		}: {
			model: string;
			type: string;
			into: string;
			from: string[];
			keep: Record<string, string>;
			note?: string;
		}) =>
			unwrap(
				api.POST(
					"/api/graphs/{graph}/models/{model}/types/{type}/records/merge",
					{
						params: { path: { graph, model, type } },
						body: { ...body, note: body.note || null },
					},
				),
			),
	});
}

export function useRunLoad(graph: string) {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: (id: string) =>
			unwrap(
				api.POST("/api/graphs/{graph}/loads/{load_id}/run", {
					params: { path: loadAt(graph, id) },
				}),
			),
		onSuccess: () =>
			void queries.invalidateQueries({ queryKey: dataKeys.loads(graph) }),
	});
}

/** Drop a draft and its file; a load already gone is fine. */
export async function discardLoad(graph: string, id: string): Promise<void> {
	await api.DELETE("/api/graphs/{graph}/loads/{load_id}", {
		params: { path: loadAt(graph, id) },
	});
}

/** Save a load's file, or its refused rows as CSV, through the signed-in client. */
export async function download(
	graph: string,
	id: string,
	what: "file" | "refusals.csv",
	name: string,
): Promise<void> {
	const path =
		what === "file"
			? ("/api/graphs/{graph}/loads/{load_id}/file" as const)
			: ("/api/graphs/{graph}/loads/{load_id}/refusals.csv" as const);
	const blob = await unwrap(
		api.GET(path, { params: { path: loadAt(graph, id) }, parseAs: "blob" }),
	);
	const url = URL.createObjectURL(blob as Blob);
	const link = document.createElement("a");
	link.href = url;
	link.download = name;
	link.click();
	URL.revokeObjectURL(url);
}

// ── storage ─────────────────────────────────────────────────────────────────

export function useStorage() {
	return useQuery({
		queryKey: dataKeys.storage,
		queryFn: () => unwrap(api.GET("/api/storage")),
	});
}

export function useSetStorage() {
	const queries = useQueryClient();
	return useMutation({
		mutationFn: (connection: string | null) =>
			unwrap(api.PUT("/api/storage", { body: { connection_id: connection } })),
		onSuccess: (found) => queries.setQueryData(dataKeys.storage, found),
	});
}
