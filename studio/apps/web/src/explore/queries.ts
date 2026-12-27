/**
 * Explore's boards through the engine: list, get, create, delete, remove a
 * panel, and read a board's sources.
 *
 * A board holds sources, never values; a read runs every source (or the
 * `panels` named) in a World and answers the values with the engine's own
 * times (`read_at`, `stale_at`, `took_ms`). A read is a POST — it records a run
 * per source — so it never refetches by itself: it runs when a board opens,
 * on Refresh, and for the panels a patch added or changed. Every call throws
 * the engine's problem body on failure; show it with `problemMessage`.
 */
import type { components } from "@invana-studio/api-client";
import {
	useMutation,
	useQueries,
	useQuery,
	useQueryClient,
} from "@tanstack/react-query";
import { api } from "@/app/session";

type S = components["schemas"];
export type BoardOut = S["BoardOut"];
export type BoardRead = S["BoardRead"];
export type BoardSummary = S["BoardSummary"];
export type BoardSpec = S["BoardSpec"];
export type EnginePanel = S["Panel"];
export type PanelRead = S["PanelRead"];
export type Story = S["Story"];
export type StoryRead = S["StoryRead"];
export type StepRead = S["StepRead"];
export type RefRead = S["RefRead"];
export type RunDetail =
	S["invana__backend__ontology__queryplan__log__RunDetail"];

async function unwrap<T>(
	call: Promise<{ data?: T; error?: unknown }>,
): Promise<T> {
	const { data, error } = await call;
	if (error !== undefined) throw error;
	return data as T;
}

export const boardKeys = {
	all: (graph: string) => ["graphs", graph, "boards"] as const,
	/** Every World's list; never the reads, which a refetch would run again. */
	lists: (graph: string) => ["graphs", graph, "boards", "list"] as const,
	list: (graph: string) => ["graphs", graph, "boards", "list"] as const,
	board: (graph: string, board: string) =>
		["graphs", graph, "boards", "board", board] as const,
	read: (graph: string, board: string, world: string) =>
		["graphs", graph, "boards", "read", board, world] as const,
	story: (graph: string, board: string) =>
		["graphs", graph, "boards", "story", board] as const,
};

const at = (graph: string, board: string) => ({ graph, board });

/** One recorded run: the model versions it read, its World's scope and its shape, for a panel's Read from. */
export function useRun(graph: string, run: string | null) {
	return useQuery({
		queryKey: ["graphs", graph, "runs", run],
		enabled: !!run,
		staleTime: Number.POSITIVE_INFINITY,
		queryFn: () =>
			unwrap(
				api.GET("/api/graphs/{graph}/runs/{run_id}", {
					params: { path: { graph, run_id: run ?? "" } },
				}),
			),
	});
}

/** The caller's boards in every World, latest first; each names its World. */
export function useBoards(graph: string) {
	return useQuery({
		queryKey: boardKeys.list(graph),
		queryFn: () =>
			unwrap(
				api.GET("/api/graphs/{graph}/boards", {
					params: { path: { graph } },
				}),
			),
	});
}

/** The open boards, as saved. */
export function useOpenBoards(graph: string, boards: string[]) {
	return useQueries({
		queries: boards.map((board) => ({
			queryKey: boardKeys.board(graph, board),
			queryFn: () =>
				unwrap(
					api.GET("/api/graphs/{graph}/boards/{board}", {
						params: { path: at(graph, board) },
					}),
				),
		})),
	});
}

/** The board's stored story (captions, panels, cameras); `on` once its read says it has one. */
export function useStory(graph: string, board: string, on: boolean) {
	return useQuery({
		queryKey: boardKeys.story(graph, board),
		queryFn: () =>
			unwrap(
				api.GET("/api/graphs/{graph}/boards/{board}/story", {
					params: { path: at(graph, board) },
				}),
			),
		enabled: on,
	});
}

/** Read `board`'s sources in `world`; `panels` reads only those. */
export function readBoard(
	graph: string,
	board: string,
	world: string,
	panels?: string[],
): Promise<BoardRead> {
	return unwrap(
		api.POST("/api/graphs/{graph}/boards/{board}/read", {
			params: {
				path: at(graph, board),
				query: { world, ...(panels?.length ? { panel: panels } : {}) },
			},
		}),
	);
}

/**
 * The open boards' reads in `world`: each runs when its board opens and again
 * on `refetch` (Refresh); never on focus, on a timer, or when something else
 * marks the Graph's queries stale (an outage that ended, a changed model). One
 * that has not read yet still does then. A read is dropped once no board shows
 * it, so opening the board again reads again.
 */
export function useBoardReads(graph: string, boards: string[], world: string) {
	return useQueries({
		queries: boards.map((board) => ({
			queryKey: boardKeys.read(graph, board, world),
			queryFn: () => readBoard(graph, board, world),
			enabled: !!world,
			staleTime: "static" as const,
			gcTime: 0,
			refetchOnWindowFocus: false,
			refetchOnReconnect: false,
		})),
	});
}

/**
 * Read only `panels` of `board` again and fold them into its read; the others
 * keep theirs. With no read to fold into (the board was closed meanwhile), the
 * answer is left out: kept, it would pass for the whole board's read.
 */
export function useReadPanels(graph: string) {
	const client = useQueryClient();
	return useMutation({
		mutationFn: (v: { board: string; world: string; panels: string[] }) =>
			readBoard(graph, v.board, v.world, v.panels),
		onSuccess: (fresh, v) => {
			client.setQueryData<BoardRead>(
				boardKeys.read(graph, v.board, v.world),
				(old) => {
					if (!old) return undefined;
					// The fresh panels are newer than the rest, so the board's oldest read stays the full read's.
					const kept = old.panels.filter((p) => !v.panels.includes(p.panel));
					return {
						...old,
						panels: [...kept, ...fresh.panels],
						// Answered for the whole board, so a first map brings the operator's setting with it.
						map_basemap: fresh.map_basemap,
					};
				},
			);
		},
	});
}

/** A new board; a draw from the left is one, with one canvas panel of up to 25. */
export function useCreateBoard(graph: string) {
	const client = useQueryClient();
	return useMutation({
		mutationFn: (body: S["BoardIn"]) =>
			unwrap(
				api.POST("/api/graphs/{graph}/boards", {
					params: { path: { graph } },
					body,
				}),
			),
		onSuccess: (board) => {
			client.setQueryData(boardKeys.board(graph, board.id), board);
			void client.invalidateQueries({ queryKey: boardKeys.lists(graph) });
		},
	});
}

/** Delete a board of the caller's. */
/**
 * Fork a board at a turn of its conversation (left out, its last): a new board as it stood then,
 * on a session that carries on from there.
 */
export function useForkBoard(graph: string) {
	const client = useQueryClient();
	return useMutation({
		mutationFn: ({ board, turn }: { board: string; turn?: number }) =>
			unwrap(
				api.POST("/api/graphs/{graph}/boards/{board}/fork", {
					params: { path: at(graph, board) },
					body: { turn: turn ?? null },
				}),
			),
		onSuccess: () => {
			void client.invalidateQueries({ queryKey: boardKeys.lists(graph) });
		},
	});
}

/** Retitle a board; the board and the lists that name it are read again. */
export function useRenameBoard(graph: string) {
	const client = useQueryClient();
	return useMutation({
		mutationFn: ({ board, title }: { board: string; title: string }) =>
			unwrap(
				api.PATCH("/api/graphs/{graph}/boards/{board}", {
					params: { path: at(graph, board) },
					body: { title },
				}),
			),
		onSuccess: (_, { board }) => {
			void client.invalidateQueries({
				queryKey: boardKeys.board(graph, board),
			});
			void client.invalidateQueries({ queryKey: boardKeys.lists(graph) });
		},
	});
}

export function useDeleteBoard(graph: string) {
	const client = useQueryClient();
	return useMutation({
		mutationFn: (board: string) =>
			unwrap(
				api.DELETE("/api/graphs/{graph}/boards/{board}", {
					params: { path: at(graph, board) },
				}),
			),
		onSuccess: (_, board) => {
			client.removeQueries({ queryKey: boardKeys.board(graph, board) });
			void client.invalidateQueries({
				queryKey: boardKeys.lists(graph),
			});
		},
	});
}

/** The board without one panel; the engine refuses its last (`board.empty`). */
export function useRemovePanel(graph: string) {
	const client = useQueryClient();
	return useMutation({
		mutationFn: (v: { board: string; panel: string }) =>
			unwrap(
				api.DELETE("/api/graphs/{graph}/boards/{board}/panels/{panel}", {
					params: { path: { ...at(graph, v.board), panel: v.panel } },
				}),
			),
		onSuccess: (board) => {
			client.setQueryData(boardKeys.board(graph, board.id), board);
			void client.invalidateQueries({
				queryKey: boardKeys.lists(graph),
			});
		},
	});
}
