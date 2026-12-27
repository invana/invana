/**
 * Explore: the boards open as tabs, each read in its own World, shown read-only in its header.
 *
 * A board holds sources, never values; opening it reads every source, Refresh
 * reads them again, and a follow-up the assistant patches in reads only the
 * panels it added or changed, marked Added or Changed. Every time and number on
 * a board is the engine's (`toKit.ts`).
 *
 * The assistant reads with the page: every turn carries the World and the open
 * board as page context, and a `board` block it answers opens a created board
 * as a new tab, or folds a patch into the open one.
 *
 * What a viewer did on a canvas is unsaved; a Refresh, a World change, closing
 * a tab or leaving Explore asks first (`DropsWork.tsx`), and a reload asks
 * through the browser.
 */

import { BoardPages, type BoardPagesSpec } from "@invana/boards";
import {
	APP_PANELS,
	AppPanelsProvider,
	AppStory,
} from "@invana/canvas-ui/app-panels";
import { type GraphCanvas, readCssColor } from "@invana/graph";
import { dataVar } from "@invana/styling/color";
import { Button, ConfirmDelete, EmptyState } from "@invana/ui";
import { useQueryClient } from "@tanstack/react-query";
import {
	BookOpen,
	Ellipsis,
	Info,
	RefreshCw,
	Sparkles,
	Trash2,
	X,
} from "lucide-react";
import {
	Fragment,
	useCallback,
	useEffect,
	useMemo,
	useRef,
	useState,
} from "react";
import {
	useBlocker,
	useNavigate,
	useParams,
	useSearchParams,
} from "react-router";
import { useCrumbName } from "@/app/crumbNames";
import { ProblemAlert } from "@/app/ProblemAlert";
import { ErrorAlert, Loading, NotFound } from "@/app/states";
import { useAssistant } from "@/assistant/AssistantProvider";
import { useHues } from "@/model/hues";
import { modelPaths } from "@/model/paths";
import { useGlobalModel } from "@/model/queries";
import { WorldDialog } from "@/model/WorldDialog";
import type { WorldSeed } from "@/model/worldDraft";
import { useSettingsRoute } from "@/settings/route";
import {
	CanvasProbe,
	type CanvasWork,
	canvasWork,
	DropsWorkDialog,
	hasWork,
} from "./DropsWork";
import { useExpandSource } from "./expand";
import { NewBoardWorld } from "./NewBoardWorld";
import { explorePaths } from "./paths";
import {
	type BoardOut,
	type BoardRead,
	boardKeys,
	useBoardReads,
	useDeleteBoard,
	useForkBoard,
	useOpenBoards,
	useReadPanels,
	useRemovePanel,
	useStory,
} from "./queries";
import { ReadFrom } from "./ReadFrom";
import { RenameBoard } from "./RenameBoard";
import { SelectionChips } from "./SelectionChips";
import { typeName } from "./shortNames";
import { type StoryFocus, storySteps } from "./storySteps";
import {
	ACTIONS,
	BOARD_MENU,
	canvasRef,
	type Drawn,
	drawnFrom,
	type Kinds,
	type Mark,
	toKitBoard,
} from "./toKit";
import { DEFAULT_WORLD, isMissing, useExploreWorld } from "./world";
import {
	useSeedOf,
	WORLD_AROUND_MENUS,
	WorldAroundCommand,
	WorldAroundSaved,
} from "./worldAround";
import { useWorldDefinition } from "./worldDefinition";

const ICONS = {
	refresh: RefreshCw,
	more: Ellipsis,
	delete: Trash2,
	remove: X,
	story: BookOpen,
	info: Info,
};
const TICK_MS = 30_000;

/** Each node type's key property, by `Model.type`, from the active versions. */
function useTypeKeys(graph: string): Map<string, string> {
	const models = useGlobalModel(graph).data?.models;
	return useMemo(() => {
		const keys = new Map<string, string>();
		for (const m of models ?? [])
			for (const t of m.active_version?.node_types ?? []) {
				const key =
					t.properties.find((p) => p.key)?.name ??
					t.inherited.find((i) => i.property.key)?.property.name;
				if (key) keys.set(`${m.name}.${t.name}`, key);
			}
		return keys;
	}, [models]);
}

/** A hue's colour, resolved from its data token, as the canvas takes it. */
function colourOfHue(hue: number): string | undefined {
	const n = readCssColor(dataVar(hue));
	return n === undefined ? undefined : `#${n.toString(16).padStart(6, "0")}`;
}

/** The canvas panels of `board`, with how many nodes and edges their read drew. */
function canvasesOf(board: BoardOut, read: BoardRead | undefined) {
	return board.spec.rows
		.flatMap((r) => r.panels)
		.filter((p) => p.kind === "canvas")
		.map((p) => {
			const drawn = read?.panels.find((x) => x.panel === p.id);
			return {
				id: canvasRef(board.id, p.id),
				nodes: drawn?.nodes.length ?? 0,
				edges: drawn?.edges.length ?? 0,
			};
		});
}

interface Asking {
	work: CanvasWork;
	action: string;
	then: () => void;
}

export function ExplorePage() {
	const { graph = "", board: routed } = useParams();
	const hue = useHues(graph);
	const [search] = useSearchParams();
	const navigate = useNavigate();
	const client = useQueryClient();
	const assistant = useAssistant();
	const {
		world,
		loading,
		error: worldsError,
		missing,
	} = useExploreWorld(graph);
	const [open, setOpen] = useState<string[]>([]);
	const [marks, setMarks] = useState<Record<string, Record<string, Mark>>>({});
	const [asking, setAsking] = useState<Asking | null>(null);
	const [deleting, setDeleting] = useState<BoardOut | null>(null);
	const [around, setAround] = useState<WorldSeed | null>(null);
	const [aroundSaved, setAroundSaved] = useState<string | null>(null);
	const seedOf = useSeedOf(graph);
	const [renaming, setRenaming] = useState<BoardOut | null>(null);
	const [now, setNow] = useState(Date.now());
	// The board whose Story is playing, and the panel and records its step shows.
	const [playing, setPlaying] = useState<string | null>(null);
	const [storyFocus, setStoryFocus] = useState<StoryFocus | null>(null);
	const engines = useRef(new Map<string, GraphCanvas | null>());
	const keys = useTypeKeys(graph);
	const definition = useWorldDefinition(graph, world);

	// Another Graph, another set of tabs.
	// biome-ignore lint/correctness/useExhaustiveDependencies: reset on the Graph alone
	useEffect(() => {
		setOpen([]);
		setMarks({});
	}, [graph]);

	// The board in the address opens as a tab.
	useEffect(() => {
		if (routed)
			setOpen((now) => (now.includes(routed) ? now : [...now, routed]));
	}, [routed]);

	useEffect(() => {
		const id = setInterval(() => setNow(Date.now()), TICK_MS);
		return () => clearInterval(id);
	}, []);

	const saved = useOpenBoards(graph, open);
	const boards = saved.map((q) => q.data);
	const reads = useBoardReads(graph, open, world ?? "");
	const settingsRoute = useSettingsRoute();
	const readPanels = useReadPanels(graph);
	const remove = useRemovePanel(graph);
	const [removing, setRemoving] = useState<{
		board: string;
		panel: string;
	} | null>(null);
	const drop = useDeleteBoard(graph);
	const fork = useForkBoard(graph);
	const [readFrom, setReadFrom] = useState<{
		run: string;
		panel: string;
	} | null>(null);

	// A board gone (deleted elsewhere, or never the caller's) says so while it is the one on screen;
	// its tab leaves only once the reader has moved off it, never silently under their eyes.
	const routedSaved = saved[open.indexOf(routed ?? "")];
	const gone = open
		.filter((id, i) => id !== routed && saved[i]?.isError)
		.join(",");
	useEffect(() => {
		if (gone) setOpen((now) => now.filter((b) => !gone.split(",").includes(b)));
	}, [gone]);

	// A board opened by its address alone reads in its own World.
	const routedBoard = boards[open.indexOf(routed ?? "")];
	useCrumbName(routed, routedBoard?.title);
	useEffect(() => {
		if (routed && routedBoard && !search.has("world")) {
			const to = explorePaths.board(
				graph,
				routed,
				routedBoard.world.name,
				search.get("story") === "1",
			);
			// Settings, open over the page, stays open.
			const settings = search.get("settings");
			navigate(
				settings
					? `${to}&settings=${encodeURIComponent(settings).replaceAll("%2F", "/")}`
					: to,
				{ replace: true },
			);
		}
	}, [routed, routedBoard, search, graph, navigate]);

	// The Story of the board on screen: played when asked for (`?story=1`, a header action).
	// No board in the address is no board on screen: the tabs stay, none is picked.
	const activeId = routed ?? "";
	const activeRead = reads[open.indexOf(activeId)];
	const activeBoard = boards[open.indexOf(activeId)];
	const hasStory = !!activeRead?.data?.story;
	const storyOf = useStory(graph, activeId, hasStory);
	const asked = search.get("story") === "1";
	const readAgain = useRef(false);
	useEffect(() => {
		if (playing && playing !== activeId) setPlaying(null);
	}, [playing, activeId]);
	const closeStory = useCallback(() => setPlaying(null), []);
	const walk = useMemo(
		() =>
			activeBoard && activeRead?.data?.story && storyOf.data
				? storySteps(activeBoard, activeRead.data, storyOf.data)
				: null,
		[activeBoard, activeRead?.data, storyOf.data],
	);
	const onStep = useCallback(
		(s: { id: string; panel: string } | null) =>
			setStoryFocus(
				s ? { panel: s.panel, lit: walk?.lit.get(s.id) ?? [] } : null,
			),
		[walk],
	);

	// The assistant reads with the page: the World, and the open board's spec.
	const { setPageContext } = assistant;
	useEffect(() => {
		setPageContext([
			...(world
				? [{ kind: "world", ref: world, label: `World ${world}` }]
				: []),
			...(routedBoard
				? [
						{
							kind: "board",
							ref: routedBoard.id,
							label: `Board ${routedBoard.title}`,
						},
					]
				: []),
		]);
	}, [world, routedBoard, setPageContext]);
	useEffect(() => () => setPageContext([]), [setPageContext]);
	// …and says where it reads: the World's chip under the session's header.
	const { setPageWorld } = assistant;
	useEffect(() => {
		setPageWorld(world && definition ? { ref: world, definition } : null);
	}, [world, definition, setPageWorld]);
	useEffect(() => () => setPageWorld(null), [setPageWorld]);

	// The panel shows the open board's conversation; with no board open, the last one used off a board.
	const { bindBoard, holdBoard } = assistant;
	useEffect(() => {
		// Still loading: a question waits for it. A board that will not load is no board.
		if (routed && !routedBoard && !routedSaved?.isError) return holdBoard();
		bindBoard(
			routedBoard
				? { id: routedBoard.id, session: routedBoard.session_id ?? null }
				: null,
			() => navigate(explorePaths.home(graph, world)),
		);
	}, [
		routed,
		routedBoard,
		routedSaved?.isError,
		bindBoard,
		holdBoard,
		navigate,
		graph,
		world,
	]);
	useEffect(() => () => bindBoard(null), [bindBoard]);

	// The assistant's board blocks: a created board opens; a patch reads what it added or changed.
	const handled = useRef(new Set<string>());
	const blocks = assistant.live?.blocks;
	useEffect(() => {
		if (!blocks || !world) return;
		blocks.forEach((b, i) => {
			const key = `${assistant.sessionId}:${assistant.live?.n}:${i}`;
			if (
				(b.kind !== "board" && b.kind !== "story") ||
				handled.current.has(key)
			)
				return;
			handled.current.add(key);
			const id = String(b.board);
			if (b.kind === "story") {
				// A story told or replaced: the next read carries it, and the stored one is stale.
				void client.invalidateQueries({ queryKey: boardKeys.story(graph, id) });
				return;
			}
			void client.invalidateQueries({ queryKey: boardKeys.lists(graph) });
			void client.invalidateQueries({ queryKey: boardKeys.board(graph, id) });
			const touched = [
				...((b.added as string[]) ?? []),
				...((b.changed as string[]) ?? []),
			];
			if (b.action === "patched" && open.includes(id)) {
				setMarks((m) => ({
					...m,
					[id]: Object.fromEntries([
						...((b.added as string[]) ?? []).map((p) => [p, "added" as const]),
						...((b.changed as string[]) ?? []).map((p) => [
							p,
							"changed" as const,
						]),
					]),
				}));
				if (touched.length)
					readPanels.mutate({ board: id, world, panels: touched });
				return;
			}
			navigate(explorePaths.board(graph, id, world));
		});
	}, [blocks, world, graph, open, client, navigate, readPanels, assistant]);

	const canvasesIn = useCallback(
		(ids: string[]) =>
			ids.flatMap((id) => {
				const i = open.indexOf(id);
				const b = boards[i];
				return b ? canvasesOf(b, reads[i]?.data) : [];
			}),
		[open, boards, reads],
	);

	/** Run `then`, asking first when it drops canvas work on `ids`. */
	const guard = useCallback(
		(ids: string[], action: string, then: () => void) => {
			const work = canvasWork(engines, canvasesIn(ids));
			if (hasWork(work)) setAsking({ work, action, then });
			else then();
		},
		[canvasesIn],
	);

	useEffect(() => {
		if (!asked || !routed || routed !== activeId || !activeRead) return;
		if (hasStory) {
			setPlaying(routed);
			navigate(explorePaths.board(graph, routed, world), { replace: true });
		} else if (!activeRead.isFetching && !readAgain.current) {
			// The story was told after this read: read again to get it.
			readAgain.current = true;
			guard([routed], "Refresh", () => void activeRead.refetch());
		}
	}, [
		asked,
		routed,
		activeId,
		activeRead,
		hasStory,
		graph,
		world,
		navigate,
		guard,
	]);

	// Leaving Explore or changing the World drops every canvas's work: ask, naming what was counted then.
	const leavingWork = useRef<CanvasWork | null>(null);
	const blocker = useBlocker(({ currentLocation, nextLocation }) => {
		const leaving = !nextLocation.pathname.startsWith(`/g/${graph}/explore`);
		const worldOf = (s: string) => new URLSearchParams(s).get("world");
		const moved =
			worldOf(nextLocation.search) !== worldOf(currentLocation.search);
		if (!leaving && !moved) return false;
		leavingWork.current = canvasWork(engines, canvasesIn(open));
		return hasWork(leavingWork.current);
	});
	useEffect(() => {
		const onUnload = (e: BeforeUnloadEvent) => {
			if (hasWork(canvasWork(engines, canvasesIn(open)))) e.preventDefault();
		};
		window.addEventListener("beforeunload", onUnload);
		return () => window.removeEventListener("beforeunload", onUnload);
	}, [canvasesIn, open]);

	const refresh = (id: string) =>
		guard([id], "Refresh", () => {
			setMarks((m) => ({ ...m, [id]: {} }));
			void reads[open.indexOf(id)]?.refetch();
		});

	const close = (id: string) =>
		guard([id], "Close", () => {
			const rest = open.filter((b) => b !== id);
			setOpen(rest);
			if (routed === id) {
				const next = rest.at(-1);
				navigate(
					next
						? explorePaths.board(graph, next, world)
						: explorePaths.home(graph, world),
				);
			}
		});

	const onAction = (
		action: string,
		ctx?: { pageId?: string; panelId?: string; option?: string },
	) => {
		const id = ctx?.pageId;
		if (!id) return;
		if (action === "select")
			return navigate(explorePaths.board(graph, id, world));
		if (action === "close") return close(id);
		if (action === ACTIONS.refresh) return refresh(id);
		if (action === ACTIONS.story) return setPlaying(id);
		if (action === ACTIONS.openWorld)
			return navigate(modelPaths.world(graph, world ?? DEFAULT_WORLD));
		if (action === ACTIONS.menu && ctx?.option === BOARD_MENU.rename)
			return setRenaming(boards[open.indexOf(id)] ?? null);
		if (action === ACTIONS.menu && ctx?.option === BOARD_MENU.delete)
			return setDeleting(boards[open.indexOf(id)] ?? null);
		if (action === ACTIONS.menu && ctx?.option === BOARD_MENU.fork)
			// A fork is a new board on a session that carries on from this one's; it opens.
			return fork.mutate(
				{ board: id },
				{
					onSuccess: (made) =>
						navigate(explorePaths.board(graph, made.id, made.world.name)),
				},
			);
		if (action === ACTIONS.remove && ctx?.panelId)
			return setRemoving({ board: id, panel: ctx.panelId });
		if (action === ACTIONS.readFrom && ctx?.panelId) {
			const i = open.indexOf(id);
			const read = reads[i]?.data?.panels.find((p) => p.panel === ctx.panelId);
			const panel = boards[i]?.spec.rows
				.flatMap((r) => r.panels)
				.find((p) => p.id === ctx.panelId);
			if (read?.run_id)
				return setReadFrom({
					run: read.run_id,
					panel: panel?.title || panel?.kind || "This panel",
				});
		}
	};

	// One graph per read: a re-read is a new graph, laid out again; every other canvas keeps its own.
	const drawn = useRef<Drawn>(new Map());
	const readData = reads.map((r) => r.data);
	const readStamp = readData
		.map((r) => r?.panels.map((p) => p.read_at).join())
		.join("|");
	// biome-ignore lint/correctness/useExhaustiveDependencies: rebuilt when a read lands, by its stamp
	const graphs = useMemo(() => {
		drawn.current = drawnFrom(
			open.map((board, i) => ({ board, read: readData[i] })),
			drawn.current,
		);
		return drawn.current;
	}, [open, readStamp]);
	const resolveData = useCallback(
		(ref: string) => graphs.get(ref)?.graph,
		[graphs],
	);
	const expand = useExpandSource(graph, world);

	const spec: BoardPagesSpec<Kinds> = {
		pages: open.flatMap((id, i) => {
			const board = boards[i];
			if (!board) return [];
			return [
				{
					id,
					title: board.title,
					closable: true,
					board: toKitBoard(board, {
						read: reads[i]?.data,
						reading: !!reads[i]?.isFetching,
						now,
						keys,
						colourOf: (model: string) => colourOfHue(hue(model)),
						marks: marks[id] ?? {},
						world: definition,
						story: playing === id && storyFocus ? storyFocus : undefined,
					}),
				},
			];
		}),
		active: routed ?? null,
		selectAction: "select",
		closeAction: "close",
	};

	const failed =
		reads.find((r) => r.error)?.error ?? remove.error ?? fork.error;
	const downIssue = activeRead?.data?.panels.find(
		(p) => p.issue?.code === "source_unavailable",
	)?.issue;
	const down = downIssue && { code: downIssue.code, detail: downIssue.message };

	if (loading) return <Loading />;
	if (worldsError)
		return isMissing(worldsError) ? (
			<NotFound thing="Graph" backTo="/" backLabel="Back to Home" />
		) : (
			<ErrorAlert error={worldsError} title="Explore didn't load" />
		);
	if (missing)
		return (
			<NotFound
				thing="World"
				backTo={explorePaths.home(graph)}
				backLabel="Back to Explore"
			/>
		);

	const removingPanel = removing
		? boards
				.find((b) => b?.id === removing.board)
				?.spec.rows.flatMap((r) => r.panels)
				.find((x) => x.id === removing.panel)
		: undefined;
	const removingTitle = removingPanel?.title || removingPanel?.kind || "panel";
	return (
		<div className="flex h-full min-h-0 flex-col">
			<h1 className="sr-only">Explore</h1>
			{failed && (
				<div className="px-3 py-1">
					<ProblemAlert
						error={failed}
						fixes={{
							retry: () => refresh(activeId),
							"open-connection": () => settingsRoute.go("connections"),
						}}
					/>
				</div>
			)}
			{down && !failed && (
				// Every panel on a board whose database is down fails the same way: said once, above them.
				<div className="px-3 py-1">
					<ProblemAlert
						error={down}
						fixes={{
							retry: () => refresh(activeId),
							"open-connection": () => settingsRoute.go("connections"),
						}}
					/>
				</div>
			)}
			{routed && routedSaved?.isError ? (
				isMissing(routedSaved.error) ? (
					<NotFound
						thing="Board"
						backTo={explorePaths.home(graph, world)}
						backLabel="Back to Explore"
					/>
				) : (
					<ErrorAlert
						error={routedSaved.error}
						title="That board didn't load"
					/>
				)
			) : spec.pages.length ? (
				<AppPanelsProvider
					resolveData={resolveData}
					expand={expand}
					typeName={typeName}
					menus={WORLD_AROUND_MENUS}
				>
					{canvasesIn(open).map((c) => (
						<Fragment key={c.id}>
							<CanvasProbe id={c.id} engines={engines} />
							<SelectionChips id={c.id} />
							<WorldAroundCommand
								id={c.id}
								seedOf={seedOf}
								onPick={setAround}
							/>
						</Fragment>
					))}
					<div className="relative min-h-0 flex-1">
						<BoardPages
							spec={spec}
							registry={APP_PANELS}
							icons={ICONS}
							onAction={onAction}
							empty={
								<EmptyState
									title="A new board"
									description="Ask the assistant; its answer opens here as a board, with this conversation as its own."
								/>
							}
						/>
						{playing && walk && (
							<AppStory
								key={playing}
								steps={walk.steps}
								label={storyOf.data?.title || activeBoard?.title}
								onStep={onStep}
								onClose={closeStory}
							/>
						)}
						{aroundSaved && (
							<WorldAroundSaved
								graph={graph}
								name={aroundSaved}
								world={world}
								onSwitch={() => {
									setAroundSaved(null);
									navigate(
										routed
											? explorePaths.board(graph, routed, aroundSaved)
											: explorePaths.home(graph, aroundSaved),
									);
								}}
								onClose={() => setAroundSaved(null)}
							/>
						)}
					</div>
					{around && (
						<WorldDialog
							key={`${around.model}.${around.type}:${around.value}`}
							graph={graph}
							seed={around}
							open
							onOpenChange={(o) => !o && setAround(null)}
							onSaved={setAroundSaved}
						/>
					)}
				</AppPanelsProvider>
			) : (
				<EmptyState
					title="Ask the assistant, or draw a type"
					description={
						<>
							<span className="inline-flex flex-wrap items-center justify-center gap-1">
								A new board lays out what you ask in the World
								<NewBoardWorld graph={graph} />
							</span>
							<span className="block">
								Pick a type on the left to draw up to 25 of it.
							</span>
						</>
					}
				>
					<Button variant="outline" onClick={() => assistant.setOpen(true)}>
						<Sparkles />
						Ask the assistant
					</Button>
				</EmptyState>
			)}

			<DropsWorkDialog
				work={
					asking?.work ??
					(blocker.state === "blocked" ? leavingWork.current : null)
				}
				action={asking?.action ?? "Leave"}
				onConfirm={() => {
					if (asking) {
						asking.then();
						setAsking(null);
					} else blocker.proceed?.();
				}}
				onCancel={() => {
					setAsking(null);
					blocker.reset?.();
				}}
			/>

			{readFrom && (
				<ReadFrom
					graph={graph}
					run={readFrom.run}
					panel={readFrom.panel}
					onClose={() => setReadFrom(null)}
				/>
			)}
			<ConfirmDelete
				light
				open={removing !== null}
				onOpenChange={(o) => {
					if (!o) {
						setRemoving(null);
						remove.reset();
					}
				}}
				title={`Remove the ${removingTitle} from this board?`}
				description="The board keeps its other panels."
				label="Remove"
				pending={remove.isPending}
				error={remove.error ? <ProblemAlert error={remove.error} /> : undefined}
				onConfirm={() => {
					if (removing)
						remove.mutate(removing, { onSuccess: () => setRemoving(null) });
				}}
			/>
			{renaming && (
				<RenameBoard
					graph={graph}
					board={renaming}
					onClose={() => setRenaming(null)}
				/>
			)}
			<ConfirmDelete
				open={deleting !== null}
				onOpenChange={(o) => {
					if (!o) {
						setDeleting(null);
						drop.reset();
					}
				}}
				title={`Delete board ${deleting?.title ?? ""}?`}
				description="Its panels and story are part of it, so they go with it."
				label="Delete"
				pending={drop.isPending}
				error={drop.error ? <ProblemAlert error={drop.error} /> : undefined}
				onConfirm={() => {
					if (!deleting) return;
					const id = deleting.id;
					drop.mutate(id, {
						onSuccess: () => {
							setDeleting(null);
							const rest = open.filter((b) => b !== id);
							setOpen(rest);
							navigate(
								rest.length
									? explorePaths.board(
											graph,
											rest[rest.length - 1] as string,
											world,
										)
									: explorePaths.home(graph, world),
							);
						},
					});
				}}
			/>
		</div>
	);
}
