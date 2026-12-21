/**
 * Where Settings is, in the URL: `?settings=<section>[/<path>…]` on whatever page
 * is open, so the page stays behind the modal, a link reopens it where it was,
 * and Back steps through it.
 *
 *     const settings = useSettingsRoute();
 *     settings.go("connections");        // open, or move to a section
 *     settings.go(`connections/${id}`);  // drill into one record
 *     settings.close();
 */

import { useNavigate, useSearchParams } from "react-router";

export const SETTINGS_PARAM = "settings";
/** Set while Add a connection serves New Graph; closing Settings drops it and the name and description it carries. */
export const FOR_PARAM = "for";
export const GRAPH_NAME_PARAM = "graph-name";
export const GRAPH_DESCRIPTION_PARAM = "graph-description";

export function useSettingsRoute() {
	const [params] = useSearchParams();
	const navigate = useNavigate();
	const value = params.get(SETTINGS_PARAM);
	const [section = "", ...path] = (value ?? "").split("/").filter(Boolean);

	// `/` is legal in a query, so it stays readable: `?settings=connections/new/neo4j`.
	const set = (next: string | null) => {
		const updated = new URLSearchParams(params);
		if (next === null) {
			updated.delete(SETTINGS_PARAM);
			updated.delete(FOR_PARAM);
			updated.delete(GRAPH_NAME_PARAM);
			updated.delete(GRAPH_DESCRIPTION_PARAM);
		} else updated.set(SETTINGS_PARAM, next);
		navigate({ search: updated.toString().replaceAll("%2F", "/") });
	};

	return {
		open: value !== null,
		section,
		/** What follows the section: `["new", "neo4j"]`, `[id, "edit"]`. */
		path,
		go: (path: string) => set(path),
		close: () => set(null),
	};
}
