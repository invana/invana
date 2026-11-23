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

export function useSettingsRoute() {
	const [params] = useSearchParams();
	const navigate = useNavigate();
	const value = params.get(SETTINGS_PARAM);
	const [section = "", ...path] = (value ?? "").split("/").filter(Boolean);

	// `/` is legal in a query, so it stays readable: `?settings=connections/new/neo4j`.
	const set = (next: string | null) => {
		const updated = new URLSearchParams(params);
		if (next === null) updated.delete(SETTINGS_PARAM);
		else updated.set(SETTINGS_PARAM, next);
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
