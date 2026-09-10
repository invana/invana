import { useCallback, useSyncExternalStore } from "react";
import { useSearchParams } from "react-router-dom";

// The left panel is a single-open accordion driven by one `?settings` param.
// Most values are the bottom-rail settings sections; the rest are page-owned
// view panels. They share the same param so the whole rail is mutually
// exclusive with the exact same toggle as the bottom items — the page (via
// GraphDetail) renders its own panel for these instead of the SettingsPanel.
//
// With the work surfaces (docs/for-developers/modules/work/spec.md) the page-owned set is the whole S12 vocabulary — sessions ·
// model · layers · projects · tasks · agents · workflows — because every new
// noun opens in the left panel and paints on the canvas rather than getting a
// page of its own. `schema` and `messages` are leftovers from the one-page decision (docs/for-developers/modules/explore/spec.md): the
// separate Modeller page is retired, so `schema` redirects onto `model` and
// `messages` onto `sessions`.
export type SettingsSection =
	| "info"
	| "connection"
	| "llms"
	| "skills"
	| "settings"
	| "datasets"
	| "events"
	| "sessions"
	| "schema"
	| "model"
	| "templates"
	| "layers"
	| "canvases"
	| "messages"
	| "projects"
	| "tasks"
	| "agents"
	| "workflows";

const DEFAULT_SECTION: SettingsSection = "info";

const SETTINGS_PARAM = "settings";

// Allow-list of valid sections. The `settings` search param is user-controlled
// (and can point at removed sections from stale links/bookmarks), so anything
// not in this set falls back to DEFAULT_SECTION rather than crashing the render
// on an undefined section lookup.
const KNOWN_SECTIONS: readonly SettingsSection[] = [
	"info",
	"connection",
	"llms",
	"skills",
	"settings",
	"datasets",
	"events",
	"sessions",
	"schema",
	"model",
	"templates",
	"layers",
	"canvases",
	"messages",
	"projects",
	"tasks",
	"agents",
	"workflows",
];

// docs/for-developers/modules/explore/spec.md retired the Modeller page, so its two panel keys now name panels
// that live on the one page. A bookmark keeps working instead of 404ing.
const ALIASES: Partial<Record<string, SettingsSection>> = {
	schema: "model",
	// Stitching moved into the Model panel and the union became a page
	// (stitch-models.md · Surfaces). A bookmark lands on the panel that now
	// holds it rather than on nothing.
	links: "model",
	messages: "sessions",
	// The connection is a field group in the one settings form, not a page of its
	// own (docs/for-developers/modules/connect-and-model/features/connect-a-database.md CD6).
	// The key stays as an alias so a bookmark lands on the group rather than 404ing.
	connection: "settings",
};

// Expanded (full-width) state is non-URL local store — shared across the
// hook's consumers via a tiny subscribable. Survives section changes but
// not full reloads (intentional: deep-links should land in the docked view).
let expandedState = false;
const expandedListeners = new Set<() => void>();
const setExpandedState = (v: boolean) => {
	if (expandedState === v) return;
	expandedState = v;
	for (const l of expandedListeners) l();
};

/**
 * URL-backed state for the docked Settings panel.
 *
 * - `isOpen`    — true when the `settings` search param is present.
 * - `section`   — the selected section (defaults to "info").
 * - `expanded`  — true when the panel is shown at full width (in-memory).
 * - `open(section?)`     — sets `?settings=<section>`.
 * - `setSection(s)`      — switches to a different section without closing.
 * - `toggleExpanded()`   — flips the in-memory expanded flag.
 * - `close()`            — removes `?settings` from URL and resets expanded.
 */
export function useSettingsPanel() {
	const [params, setParams] = useSearchParams();
	const raw = params.get(SETTINGS_PARAM);
	const isOpen = raw !== null;
	const resolved = raw ? (ALIASES[raw] ?? raw) : raw;
	const section =
		resolved && KNOWN_SECTIONS.includes(resolved as SettingsSection)
			? (resolved as SettingsSection)
			: DEFAULT_SECTION;

	const expanded = useSyncExternalStore(
		(cb) => {
			expandedListeners.add(cb);
			return () => expandedListeners.delete(cb);
		},
		() => expandedState,
		() => false,
	);

	const open = useCallback(
		(s: SettingsSection = DEFAULT_SECTION) => {
			const next = new URLSearchParams(params);
			next.set(SETTINGS_PARAM, s);
			setParams(next, { replace: true });
		},
		[params, setParams],
	);

	const setSection = useCallback(
		(s: SettingsSection) => {
			const next = new URLSearchParams(params);
			next.set(SETTINGS_PARAM, s);
			setParams(next, { replace: true });
		},
		[params, setParams],
	);

	const toggleExpanded = useCallback(() => {
		setExpandedState(!expandedState);
	}, []);

	const close = useCallback(() => {
		setExpandedState(false);
		const next = new URLSearchParams(params);
		next.delete(SETTINGS_PARAM);
		setParams(next, { replace: true });
	}, [params, setParams]);

	return { isOpen, section, expanded, open, setSection, toggleExpanded, close };
}
