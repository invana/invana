/**
 * Explore's left section, as props for the kit's `TreeView`: the Graph and World
 * pickers in its header, the caller's boards in the World, then the World's
 * node types by model with the engine's counts. A type drawn opens a new board
 * with one canvas panel of up to 25.
 *
 * The World is the page's `?world=`; without one, the default World when the
 * caller may use it, else their first. Every count is the engine's.
 */
import { dataVar } from "@invana/styling/color";
import { RichSelect, type TreeItem, type TreeViewProps } from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { Circle, Compass, Hexagon, LayoutDashboard } from "lucide-react";
import type { MouseEvent } from "react";
import {
	useLocation,
	useNavigate,
	useParams,
	useSearchParams,
} from "react-router";
import { useRecordCounts } from "@/graphdata/queries";
import { hueOf } from "@/model/board";
import { useGraphs, useWorlds } from "@/model/queries";
import { explorePaths } from "./paths";
import { useBoards, useCreateBoard } from "./queries";

const DEFAULT = "default";
export const DRAW_LIMIT = 25;

/** The World Explore reads in, and the ones the caller may pick; `world` is undefined while loading or when none is theirs. */
export function useExploreWorld(graph: string) {
	const [search] = useSearchParams();
	const worlds = useWorlds(graph);
	const usable = worlds.data
		? [
				...(worlds.data.can_use_default ? [DEFAULT] : []),
				...worlds.data.worlds.map((w) => w.name),
			]
		: [];
	const asked = search.get("world");
	const world = asked && usable.includes(asked) ? asked : usable[0];
	return {
		world,
		usable,
		/** Loaded, and no World is the caller's here. */
		none: worlds.isSuccess && usable.length === 0,
	};
}

/** Draw a type: a new board in the World with one canvas panel of up to 25 nodes, opened. */
export function useDraw(graph: string, world: string | undefined) {
	const create = useCreateBoard(graph);
	const navigate = useNavigate();
	const draw = (model: string, type: string) => {
		if (!world) return;
		create.mutate(
			{
				title: type,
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
									title: `${model}.${type} · up to ${DRAW_LIMIT}`,
									source: {
										kind: "plan",
										plan: {
											start: { type: `${model}.${type}`, where: [] },
											steps: [],
											limit: DRAW_LIMIT,
										},
									},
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
	return { draw, error: create.error, pending: create.isPending };
}

/** The pickers over the tree: the Graph, and the World every board on the page reads in. */
function ExploreTreeHeader() {
	const { graph = "" } = useParams();
	const { pathname } = useLocation();
	const navigate = useNavigate();
	const graphs = useGraphs().data ?? [];
	const { world, usable } = useExploreWorld(graph);
	return (
		<div className="flex flex-col gap-1.5 px-2 pt-2">
			<RichSelect
				label="Graph"
				triggerAriaLabel="Graph"
				triggerIcon={Hexagon}
				value={graph}
				options={graphs.map((g) => ({
					value: g.name,
					label: g.name,
					description: g.connection_kind,
				}))}
				onChange={(next) => navigate(explorePaths.home(next as string))}
			/>
			<RichSelect
				label="World"
				triggerAriaLabel="World"
				triggerIcon={Compass}
				value={world ?? ""}
				disabled={!usable.length}
				options={usable.map((w) => ({
					value: w,
					label: w === DEFAULT ? "Default" : w,
				}))}
				onChange={(next) =>
					navigate(`${pathname}?world=${encodeURIComponent(next as string)}`)
				}
			/>
		</div>
	);
}

/** Explore's tree: My boards, then the World's node types by model, each counted. */
export function useExploreTreeView(): TreeViewProps {
	const { graph = "", board = "" } = useParams();
	const navigate = useNavigate();
	const { world } = useExploreWorld(graph);
	const boards = useBoards(graph, world ?? "").data ?? [];
	const counts = useRecordCounts(graph, world).data ?? [];
	const { draw, error } = useDraw(graph, world);
	const go =
		(to: string) =>
		(_id: string | number, _label: string, event: MouseEvent) => {
			event.preventDefault();
			navigate(to);
		};
	const items: TreeItem[] = [
		...boards.map((b) => ({
			id: `board:${b.id}`,
			label: b.title,
			group: "My boards",
			icon: <LayoutDashboard aria-hidden className="size-3 shrink-0" />,
			meta: `${b.panels} panel${b.panels === 1 ? "" : "s"}`,
			href: explorePaths.board(graph, b.id, world),
			onClick: go(explorePaths.board(graph, b.id, world)),
		})),
		...counts.map((c) => ({
			id: `type:${c.model}.${c.type}`,
			label: c.type,
			group: c.model,
			icon: (
				<Circle
					aria-hidden
					className="size-3 shrink-0"
					style={{ color: dataVar(hueOf(c.model)) }}
				/>
			),
			meta: c.count.toLocaleString(),
			onClick: (_id: string | number, _label: string, event: MouseEvent) => {
				event.preventDefault();
				draw(c.model, c.type);
			},
		})),
	];
	return {
		variant: "column",
		items,
		searchable: true,
		searchPlaceholder: "Filter boards and types",
		header: (
			<>
				<ExploreTreeHeader />
				{error && (
					<p role="alert" className="text-destructive px-2 pt-1 text-xs">
						{problemMessage(error)}
					</p>
				)}
			</>
		),
		activeId: board ? `board:${board}` : undefined,
	};
}
