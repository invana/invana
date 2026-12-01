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
 *     const work = canvasWork(engines, refs, reads);                     // { expanded, hidden }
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
	hidden: number;
}

/** The viewer's unsaved work on the canvases `refs`: nodes beyond each read's, and nodes hidden. */
export function canvasWork(
	engines: Engines,
	refs: { id: string; read: number }[],
): CanvasWork {
	let expanded = 0;
	let hidden = 0;
	for (const { id, read } of refs) {
		const store = engines.current
			.get(id)
			?.layers.get<GraphLayer>(EXPLORER_IDS.graph)?.store;
		if (!store) continue;
		expanded += Math.max(0, store.nodeCount() - read);
		hidden += store.hiddenNodeCount();
	}
	return { expanded, hidden };
}

export const hasWork = (w: CanvasWork) => w.expanded > 0 || w.hidden > 0;

/** "Drops 25 expanded nodes and 2 hidden". */
export function dropsLine(w: CanvasWork): string {
	const parts = [
		w.expanded &&
			`${w.expanded.toLocaleString()} expanded node${w.expanded === 1 ? "" : "s"}`,
		w.hidden && `${w.hidden.toLocaleString()} hidden`,
	].filter(Boolean);
	return `Drops ${parts.join(" and ")}.`;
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
