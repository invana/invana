/**
 * Which of Explore's two views the left section shows: the Boards explorer or the Model explorer.
 *
 * The left nav sets it and the left section reads it. It is kept per browser, not in the address, so opening,
 * drawing or closing a board keeps the view the reader picked.
 *
 * | Export | Does |
 * |---|---|
 * | `useExploreView()` | the view picked; `boards` when none is stored |
 * | `setExploreView(view)` | picks a view and stores it |
 */
import { useSyncExternalStore } from "react";

export type ExploreView = "boards" | "models";

const KEY = "invana.explore.view";
const listeners = new Set<() => void>();

function stored(): ExploreView {
	try {
		return localStorage.getItem(KEY) === "models" ? "models" : "boards";
	} catch {
		return "boards";
	}
}

let current: ExploreView = stored();

/** Pick a view; every reader of `useExploreView` renders it. */
export function setExploreView(view: ExploreView) {
	current = view;
	try {
		localStorage.setItem(KEY, view);
	} catch {
		// A private window keeps it for this visit only.
	}
	for (const listen of listeners) listen();
}

function subscribe(listen: () => void) {
	listeners.add(listen);
	return () => listeners.delete(listen);
}

/** The view the left section shows. */
export function useExploreView(): ExploreView {
	return useSyncExternalStore(subscribe, () => current);
}
