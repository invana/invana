/**
 * Explore's left section, as props for the kit's `TreeView`: the caller's boards in the World, then the World's
 * node types by model with the engine's counts. A type drawn opens a new board
 * with one canvas panel of up to 25.
 *
 */
import { dataVar } from "@invana/styling/color";
import type { TreeItem, TreeViewProps } from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { Circle, LayoutDashboard } from "lucide-react";
import type { MouseEvent } from "react";
import { useNavigate, useParams } from "react-router";
import { count } from "@/app/PageTitle";
import { ErrorAlert } from "@/app/states";
import { useRecordCounts } from "@/graphdata/queries";
import { hueOf } from "@/model/board";
import { explorePaths } from "./paths";
import { useBoards, useCreateBoard } from "./queries";
import { useExploreWorld } from "./world";

export const DRAW_LIMIT = 25;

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

/** Explore's tree: My boards, then the World's node types by model, each counted. */
export function useExploreTreeView(): TreeViewProps {
	const { graph = "", board = "" } = useParams();
	const navigate = useNavigate();
	const { world } = useExploreWorld(graph);
	const boardsRead = useBoards(graph, world ?? "");
	const countsRead = useRecordCounts(graph, world);
	const boards = boardsRead.data ?? [];
	const counts = countsRead.data ?? [];
	const groupMeta: Record<string, string> = {};
	if (boardsRead.isSuccess)
		groupMeta["My boards"] = count(boards.length, "board");
	if (countsRead.isSuccess)
		for (const c of counts)
			groupMeta[c.model] = count(
				counts.filter((x) => x.model === c.model).length,
				"type",
			);
	const readError = boardsRead.error ?? countsRead.error;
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
		groupMeta,
		header: (
			<>
				{readError && (
					<ErrorAlert error={readError} title="The tree didn't load" />
				)}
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
