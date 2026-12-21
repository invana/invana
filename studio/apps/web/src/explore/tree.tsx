/**
 * Explore's left section, as props for the kit's `TreeView`: the Boards explorer or the Model explorer, whichever
 * the left nav picked (`view.ts`).
 *
 * | View | Shows |
 * |---|---|
 * | Boards explorer | its title with New board; Recent · All · With story tabs, as Home's Your Graphs; Find a board; the boards |
 * | Model explorer | its title; Find a type; per model, its node types then its edge types, each counted in the World |
 *
 * A node type drawn opens a new board with one canvas panel of up to 25 of its nodes; an edge type, up to 25 of its
 * edges with their end nodes.
 */

import { dataVar } from "@invana/styling/color";
import {
	Button,
	Tabs,
	TabsList,
	TabsTrigger,
	type TreeItem,
	type TreeViewProps,
} from "@invana/ui";
import {
	ArrowRight,
	Circle,
	LayoutDashboard,
	Play,
	Plus,
	Shapes,
	Sparkles,
} from "lucide-react";
import { type MouseEvent, type ReactElement, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { ago } from "@/app/ago";
import { useProblemWords } from "@/app/Disconnected";
import { count } from "@/app/PageTitle";
import { ErrorAlert } from "@/app/states";
import { useAssistant } from "@/assistant/AssistantProvider";
import { useEdgeCounts, useRecordCounts } from "@/graphdata/queries";
import { useHues } from "@/model/hues";
import { explorePaths } from "./paths";
import { type BoardSummary, useBoards, useCreateBoard } from "./queries";
import { worldLabel } from "./toKit";
import { setExploreView, useExploreView } from "./view";
import { useExploreWorld } from "./world";

export const DRAW_LIMIT = 25;
const RECENT_LIMIT = 10;

type Plan = {
	start: { type: string; where: [] };
	steps: {
		via: string;
		direction: "out";
		to: string;
		where: [];
		edge_where: [];
	}[];
	limit: number;
};

/** Draw a type: a new board in the World with one canvas panel of up to 25 nodes, or 25 edges with their ends, opened. */
export function useDraw(graph: string, world: string | undefined) {
	const create = useCreateBoard(graph);
	const navigate = useNavigate();
	const open = (title: string, panel: string, plan: Plan) => {
		if (!world) return;
		create.mutate(
			{
				title,
				world,
				spec: {
					version: 1,
					rows: [
						{
							fill: true,
							panels: [
								{
									id: "canvas",
									kind: "canvas",
									title: panel,
									source: { kind: "plan", plan },
									options: {},
								},
							],
						},
					],
				},
			},
			{
				onSuccess: (board) =>
					navigate(explorePaths.board(graph, board.id, world)),
			},
		);
	};
	/** Up to 25 nodes of `model.type`. */
	const draw = (model: string, type: string) =>
		open(type, `${model}.${type} · up to ${DRAW_LIMIT}`, {
			start: { type: `${model}.${type}`, where: [] },
			steps: [],
			limit: DRAW_LIMIT,
		});
	/** Up to 25 `model.edge` edges with their ends: from its source type, one step along it to its target type. */
	const drawEdge = (
		model: string,
		edge: string,
		source: string,
		target: string,
	) =>
		open(edge, `${model}.${edge} · up to ${DRAW_LIMIT}`, {
			start: { type: `${model}.${source}`, where: [] },
			steps: [
				{
					via: `${model}.${edge}`,
					direction: "out",
					to: `${model}.${target}`,
					where: [],
					edge_where: [],
				},
			],
			limit: DRAW_LIMIT,
		});
	return { draw, drawEdge, error: create.error, pending: create.isPending };
}

/** Explore's left section: the view the left nav picked. */
export function useExploreTreeView(): TreeViewProps {
	const view = useExploreView();
	const boards = useBoardsExplorer();
	const models = useModelExplorer();
	return view === "models" ? models : boards;
}

function Title({
	children,
	action,
}: {
	children: string;
	action?: ReactElement;
}) {
	return (
		<div className="flex items-center gap-2 pb-2">
			<h2 className="grow font-semibold text-base">{children}</h2>
			{action}
		</div>
	);
}

type Tab = "recent" | "all" | "story";

/** The boards a tab lists: Recent, the ones read, last read first, up to 10; All, every one; With story, those with one. */
function listed(boards: BoardSummary[], tab: Tab): BoardSummary[] {
	if (tab === "all") return boards;
	if (tab === "story") return boards.filter((b) => b.has_story);
	return boards
		.filter((b) => b.read_at)
		.sort((a, b) => String(b.read_at).localeCompare(String(a.read_at)))
		.slice(0, RECENT_LIMIT);
}

/** The Boards explorer: New board, the Recent · All · With story tabs, Find a board, the boards. */
function useBoardsExplorer(): TreeViewProps {
	const { graph = "", board = "" } = useParams();
	const navigate = useNavigate();
	const assistant = useAssistant();
	const read = useBoards(graph);
	const [tab, setTab] = useState<Tab>("recent");
	const boards = read.data ?? [];
	const shown = listed(boards, tab);
	const ask = () => {
		assistant.openOffBoard(null);
		assistant.setOpen(true);
	};
	const items: TreeItem[] = shown.map((b) => {
		const to = explorePaths.board(graph, b.id, b.world.name, tab === "story");
		const when = tab === "recent" && b.read_at ? b.read_at : b.updated_at;
		return {
			id: `board:${b.id}`,
			label: b.title,
			icon: <LayoutDashboard aria-hidden className="size-3 shrink-0" />,
			title: b.has_story ? `${b.title} · has a story` : b.title,
			meta: (
				<span className="inline-flex items-center gap-1">
					{b.has_story && (
						<Play aria-label="Has a story" className="size-2.5" />
					)}
					{b.world.id !== null && `${worldLabel(b.world.name)} · `}
					{ago(when)}
				</span>
			),
			href: to,
			onClick: (_id: string | number, _label: string, event: MouseEvent) => {
				event.preventDefault();
				navigate(to);
			},
		};
	});
	const none =
		read.isSuccess && boards.length === 0 ? (
			<div className="flex flex-col gap-2 py-2 text-muted-foreground">
				<span className="font-semibold text-foreground">No boards yet</span>
				<span>
					Ask the assistant and it lays one out, or draw one from a type in the
					Model explorer.
				</span>
				<span className="flex gap-2">
					<Button size="sm" onClick={ask}>
						<Sparkles />
						Ask
					</Button>
					<Button
						size="sm"
						variant="outline"
						onClick={() => setExploreView("models")}
					>
						<Shapes />
						Model explorer
					</Button>
				</span>
			</div>
		) : read.isSuccess && shown.length === 0 ? (
			<p className="py-2 text-muted-foreground">
				{tab === "recent"
					? "The boards you open show here."
					: "No board has a story yet. Ask the assistant to tell one."}
			</p>
		) : null;
	return {
		variant: "column",
		items,
		searchable: boards.length > 0,
		searchPlaceholder: "Find a board",
		header: (
			<>
				<Title
					action={
						<Button size="sm" variant="ghost" onClick={ask}>
							<Plus />
							New board
						</Button>
					}
				>
					Boards explorer
				</Title>
				{boards.length > 0 && (
					<Tabs
						size="sm"
						value={tab}
						onValueChange={(t) => setTab(t as Tab)}
						className="pb-2"
					>
						<TabsList>
							<TabsTrigger value="recent">Recent</TabsTrigger>
							<TabsTrigger value="all">All {boards.length}</TabsTrigger>
							<TabsTrigger value="story">
								With story {boards.filter((b) => b.has_story).length}
							</TabsTrigger>
						</TabsList>
					</Tabs>
				)}
				{read.error && (
					<ErrorAlert error={read.error} title="The boards didn't load" />
				)}
				{none}
			</>
		),
		activeId: board ? `board:${board}` : undefined,
	};
}

/** The Model explorer: per model, its node types then its edge types, each counted in the World; a click draws 25. */
function useModelExplorer(): TreeViewProps {
	const words = useProblemWords();
	const { graph = "" } = useParams();
	const { world } = useExploreWorld(graph);
	const hue = useHues(graph);
	const nodesRead = useRecordCounts(graph, world);
	const edgesRead = useEdgeCounts(graph, world);
	const nodes = nodesRead.data ?? [];
	const edges = edgesRead.data ?? [];
	const { draw, drawEdge, error } = useDraw(graph, world);
	const models = [
		...new Set([...nodes.map((n) => n.model), ...edges.map((e) => e.model)]),
	];
	const items: TreeItem[] = [];
	const groupMeta: Record<string, string> = {};
	for (const model of models) {
		const own = nodes.filter((n) => n.model === model);
		const along = edges.filter((e) => e.model === model);
		groupMeta[model] = count(own.length + along.length, "type");
		for (const n of own)
			items.push({
				id: `type:${model}.${n.type}`,
				label: n.type,
				group: model,
				icon: (
					<Circle
						aria-hidden
						className="size-3 shrink-0"
						style={{ color: dataVar(hue(model)) }}
					/>
				),
				title: `Draw up to ${DRAW_LIMIT} ${n.type} nodes`,
				meta: n.count.toLocaleString(),
				onClick: (_id: string | number, _label: string, event: MouseEvent) => {
					event.preventDefault();
					draw(model, n.type);
				},
			});
		for (const e of along)
			items.push({
				id: `edge:${model}.${e.type}`,
				label: e.type,
				group: model,
				icon: <ArrowRight aria-hidden className="size-3 shrink-0" />,
				title: `Draw up to ${DRAW_LIMIT} ${e.type} edges with their ends`,
				meta: `${e.source} → ${e.target} · ${e.count.toLocaleString()}`,
				onClick: (_id: string | number, _label: string, event: MouseEvent) => {
					event.preventDefault();
					drawEdge(model, e.type, e.source, e.target);
				},
			});
	}
	const readError = nodesRead.error ?? edgesRead.error;
	return {
		variant: "column",
		items,
		searchable: true,
		searchPlaceholder: "Find a type",
		groupMeta,
		header: (
			<>
				<Title>Model explorer</Title>
				{readError && (
					<ErrorAlert error={readError} title="The types didn't load" />
				)}
				{error && (
					<p role="alert" className="text-destructive px-2 pb-1 text-xs">
						{words(error)}
					</p>
				)}
			</>
		),
	};
}
