/**
 * Where Settings is, in the URL: `?settings=<section>[/<id>]` on whatever page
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
	const [section = "", detail] = (value ?? "").split("/");

	// `/` is legal in a query, so it stays readable: `?settings=connections/<id>`.
	const set = (next: string | null) => {
		const updated = new URLSearchParams(params);
		if (next === null) updated.delete(SETTINGS_PARAM);
		else updated.set(SETTINGS_PARAM, next);
		navigate({ search: updated.toString().replaceAll("%2F", "/") });
	};

	return {
		open: value !== null,
		section,
		detail,
		go: (path: string) => set(path),
		close: () => set(null),
	};
}
