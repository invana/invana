/**
 * What a viewer did on a board's canvases, and the modal that asks before it
 * is dropped.
 *
 * A canvas panel shows its source's read; whatever the viewer added (expanded)
 * or hid there is theirs and unsaved. A Refresh, a World change, leaving
 * Explore or closing a tab reads again or unmounts, and drops it — so the page
 * asks first, naming what goes ("Drops 25 expanded nodes and 2 hidden").
 *
 *     <CanvasProbe id={canvasRef(board, panel)} engines={engines} />   // inside AppPanelsProvider
 *     const work = canvasWork(engines, refs);                            // { expanded, hidden, hiddenEdges, … }
 *     <DropsWorkDialog work={work} onConfirm={…} onCancel={…} />
 */
import { EXPLORER_IDS } from "@invana/canvas-ui";
import { usePanelApp } from "@invana/canvas-ui/app-panels";
import type { GraphCanvas, GraphLayer } from "@invana/graph";
import {
	AlertDialog,
	AlertDialogAction,
	AlertDialogCancel,
	AlertDialogContent,
	AlertDialogDescription,
	AlertDialogFooter,
	AlertDialogHeader,
	AlertDialogTitle,
} from "@invana/ui";
import { type MutableRefObject, useEffect } from "react";

export type Engines = MutableRefObject<Map<string, GraphCanvas | null>>;

/** Keeps `engines` current with the live canvas named `id`; renders nothing. */
export function CanvasProbe({ id, engines }: { id: string; engines: Engines }) {
	const canvas = usePanelApp(id);
	useEffect(() => {
		engines.current.set(id, canvas);
		exposeForSpecs(id, canvas);
		return () => {
			engines.current.delete(id);
			exposeForSpecs(id, null);
		};
	}, [id, canvas, engines]);
	return null;
}

/** In a dev build, each canvas panel's engine by its id, for the end-to-end specs, which right-click its nodes. */
function exposeForSpecs(id: string, canvas: unknown) {
	if (!import.meta.env.DEV) return;
	const w = window as { __invanaExploreCanvases?: Record<string, unknown> };
	w.__invanaExploreCanvases ??= {};
	if (canvas) w.__invanaExploreCanvases[id] = canvas;
	else delete w.__invanaExploreCanvases[id];
}

export interface CanvasWork {
	expanded: number;
	expandedEdges: number;
	hidden: number;
	hiddenEdges: number;
}

/**
 * The edges the viewer hid. A dense canvas zoomed out hides edges too, with the same flag, to stay
 * readable; that thinning is paused for the count, which brings back only the edges it hid itself.
 */
function edgesHidden(canvas: GraphCanvas, store: GraphLayer["store"]): number {
	if (!store.hiddenEdgeCount()) return 0;
	const thinning = canvas.behaviours.get(EXPLORER_IDS.edgeThin);
	if (!thinning?.enabled) return store.hiddenEdgeCount();
	thinning.disable();
	const hidden = store.hiddenEdgeCount();
	thinning.enable();
	return hidden;
}

/**
 * The viewer's unsaved work on the canvases `refs`: nodes and edges beyond each read's, and those hidden.
 * Call it from an event, never while rendering: counting may touch the canvas (`edgesHidden`).
 */
export function canvasWork(
	engines: Engines,
	refs: { id: string; nodes: number; edges: number }[],
): CanvasWork {
	const work = { expanded: 0, expandedEdges: 0, hidden: 0, hiddenEdges: 0 };
	for (const { id, nodes, edges } of refs) {
		const canvas = engines.current.get(id);
		const store = canvas?.layers.get<GraphLayer>(EXPLORER_IDS.graph)?.store;
		if (!canvas || !store) continue;
		work.expanded += Math.max(0, store.nodeCount() - nodes);
		work.expandedEdges += Math.max(0, store.edgeCount() - edges);
		work.hidden += store.hiddenNodeCount();
		work.hiddenEdges += edgesHidden(canvas, store);
	}
	return work;
}

export const hasWork = (w: CanvasWork) => Object.values(w).some((n) => n > 0);

const counted = (n: number, what: string) =>
	`${n.toLocaleString()} ${what}${n === 1 ? "" : "s"}`;

/**
 * "Drops 25 expanded nodes and 2 hidden"; hidden edges are named as edges. Expanded edges are named
 * only when no node came with them.
 */
export function dropsLine(w: CanvasWork): string {
	const parts: string[] = [];
	if (w.expanded) parts.push(counted(w.expanded, "expanded node"));
	else if (w.expandedEdges)
		parts.push(counted(w.expandedEdges, "expanded edge"));
	if (w.hidden)
		parts.push(
			w.hiddenEdges
				? counted(w.hidden, "hidden node")
				: `${w.hidden.toLocaleString()} hidden`,
		);
	if (w.hiddenEdges) parts.push(counted(w.hiddenEdges, "hidden edge"));
	const last = parts.pop() ?? "";
	return `Drops ${parts.length ? `${parts.join(", ")} and ` : ""}${last}.`;
}

/** Asks before canvas work is dropped: the action reads again (or goes on), Cancel keeps the work. */
export function DropsWorkDialog({
	work,
	action,
	onConfirm,
	onCancel,
}: {
	work: CanvasWork | null;
	action: string;
	onConfirm: () => void;
	onCancel: () => void;
}) {
	return (
		<AlertDialog
			open={work !== null}
			onOpenChange={(open) => !open && onCancel()}
		>
			<AlertDialogContent>
				<AlertDialogHeader>
					<AlertDialogTitle>{action} drops your canvas work</AlertDialogTitle>
					<AlertDialogDescription>
						{work ? dropsLine(work) : ""} What you expanded or hid on a canvas
						is not saved; the board shows its sources as they read.
					</AlertDialogDescription>
				</AlertDialogHeader>
				<AlertDialogFooter>
					<AlertDialogCancel>Cancel</AlertDialogCancel>
					<AlertDialogAction
						onClick={(event) => {
							event.preventDefault();
							onConfirm();
						}}
					>
						{action}
					</AlertDialogAction>
				</AlertDialogFooter>
			</AlertDialogContent>
		</AlertDialog>
	);
}
