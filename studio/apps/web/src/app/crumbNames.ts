/**
 * The names a breadcrumb shows for an id. A route's crumbs are read off its
 * params, so a crumb that is an id (a board's) shows as the id until the page
 * that loads the thing names it here; the header then shows the name.
 *
 *     useCrumbName(board.id, board.title);   // in the page that holds the board
 *     const names = useCrumbNames();         // in the header: names[crumb] ?? crumb
 */
import { useEffect, useSyncExternalStore } from "react";

let names: Record<string, string> = {};
const listeners = new Set<() => void>();

function subscribe(listener: () => void) {
	listeners.add(listener);
	return () => listeners.delete(listener);
}

/** Every id a page has named, by id. */
export function useCrumbNames(): Record<string, string> {
	return useSyncExternalStore(subscribe, () => names);
}

/** Name ``id`` in the breadcrumb while the calling page shows it. */
export function useCrumbName(id: string | undefined, name: string | undefined) {
	useEffect(() => {
		if (!id || !name || names[id] === name) return;
		names = { ...names, [id]: name };
		for (const listener of listeners) listener();
	}, [id, name]);
}
