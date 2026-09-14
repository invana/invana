import { useCallback, useSyncExternalStore } from "react";
import { useSearchParams } from "react-router-dom";

// The left panel is a single-open accordion driven by one `?panel` param.
// **No value means no left column.** `explorer` is a key like every other, so
// the Explorer's type list closes the same way it opens; the resting page is a
// canvas with the rail beside it and nothing docked.
// Most values are the bottom-rail settings sections; the rest are page-owned
// view panels. They share the same param so the whole rail is mutually
// exclusive with the exact same toggle as the bottom items — the page (via
// GraphDetail) renders its own panel for these instead of the SettingsPanel.
//
// With the work surfaces (docs/for-developers/modules/work/spec.md) the page-owned set is the whole S12 vocabulary — sessions ·
// model · projects · tasks · agents · workflows — because every new
// noun opens in the left panel and paints on the canvas rather than getting a
// page of its own. `schema` and `messages` are leftovers from the one-page decision (docs/for-developers/modules/explore/spec.md): the
// separate Modeller page is retired, so `schema` redirects onto `model` and
// `messages` onto `sessions`.
export type SettingsSection =
	| "info"
	| "explorer"
	| "connection"
	// Retained as a *read* key, never written: the providers are a tab of
	// Settings now (G29), and `SettingsPanel` resolves this onto it so every old
	// bookmark lands on the tab that holds them.
	| "llms"
	| "skills"
	| "settings"
	| "imports"
	| "events"
	| "sessions"
	| "schema"
	| "model"
	| "templates"
	| "canvases"
	| "messages"
	| "projects"
	| "tasks"
	| "agents"
	| "workflows";

const DEFAULT_SECTION: SettingsSection = "info";

// One param per axis of the page (graph-detail-page.md G16):
//
//   ?panel=  the left column's open section — this hook
//   ?page=   what fills mainSection (the canvas pages strip)
//   ?right=  who holds rightSection — assistant | inspector, absent is closed
//
// `?settings=` was this param's first name, from when every value in it was a
// settings section. Most are not — Model, Datasets, Templates and the four work
// surfaces are the page's own panels — so the param is named for the region it
// drives rather than for the group that used to fill it. The old name is still
// **read**, so a bookmark keeps working; it is never written.
const PANEL_PARAM = "panel";
const LEGACY_PANEL_PARAM = "settings";

// A panel whose content is itself tabbed says which tab through `?tab=`. Only
// Settings uses it today (Basic · Graph · LLMs · Agents), and it exists so a
// step in the setup timeline can send someone to the tab that holds the field
// it is asking for rather than to the panel and a second click. It is dropped
// whenever the section changes without naming one, so a stale tab never leaks
// into the next panel.
const TAB_PARAM = "tab";

// Allow-list of valid sections. The `panel` search param is user-controlled
// (and can point at removed sections from stale links/bookmarks), so anything
// not in this set falls back to DEFAULT_SECTION rather than crashing the render
// on an undefined section lookup.
const KNOWN_SECTIONS: readonly SettingsSection[] = [
	"info",
	"explorer",
	"connection",
	"llms",
	"skills",
	"settings",
	"imports",
	"events",
	"sessions",
	"schema",
	"model",
	"templates",
	"canvases",
	"messages",
	"projects",
	"tasks",
	"agents",
	"workflows",
];

// Retired keys, kept as aliases so a bookmark lands on the panel that now holds
// the thing it named rather than on nothing. These are values of `?panel`; the
// param's own old name is handled by LEGACY_PANEL_PARAM above.
//
// docs/for-developers/modules/explore/spec.md retired the Modeller page, so its two panel keys now name panels
// that live on the one page.
const ALIASES: Partial<Record<string, SettingsSection>> = {
	schema: "model",
	// The panel is the Imports journal now: a run is the row, and a dataset is
	// reached from the run that wrote it
	// (docs/for-developers/modules/bring-data-in/features/inspect-what-landed.md IW7).
	datasets: "imports",
	// Stitching moved into the Model panel and the union became a page
	// (stitch-models.md · Surfaces). A bookmark lands on the panel that now
	// holds it rather than on nothing.
	links: "model",
	messages: "sessions",
	// Layers left the left column: it is a canvas control on the page strip
	// (graph-detail-page.md G18). A bookmark lands on the Explorer's type list —
	// the other panel that reads the canvas beside it.
	layers: "explorer",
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
 * - `isOpen`    — true when the `panel` search param is present.
 * - `section`   — the selected section (defaults to "info").
 * - `tab`       — the open tab inside a tabbed section, or null.
 * - `expanded`  — true when the panel is shown at full width (in-memory).
 * - `open(section?)`     — sets `?panel=<section>`.
 * - `setSection(s, tab?)` — switches section (and tab) without closing.
 * - `toggleExpanded()`   — flips the in-memory expanded flag.
 * - `close()`            — removes `?panel` from URL and resets expanded.
 *
 * Every write drops the legacy `?settings` key alongside setting `?panel`. A
 * link that arrives with the old name is honoured once and then normalised, so
 * two keys never disagree about which panel is open.
 */
export function useSettingsPanel() {
	const [params, setParams] = useSearchParams();
	const raw = params.get(PANEL_PARAM) ?? params.get(LEGACY_PANEL_PARAM);
	const tab = params.get(TAB_PARAM);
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

	const write = useCallback(
		(s: SettingsSection, t?: string) => {
			const next = new URLSearchParams(params);
			next.set(PANEL_PARAM, s);
			next.delete(LEGACY_PANEL_PARAM);
			if (t) next.set(TAB_PARAM, t);
			else next.delete(TAB_PARAM);
			setParams(next, { replace: true });
		},
		[params, setParams],
	);

	const open = useCallback(
		(s: SettingsSection = DEFAULT_SECTION, t?: string) => write(s, t),
		[write],
	);

	const setSection = useCallback(
		(s: SettingsSection, t?: string) => write(s, t),
		[write],
	);

	const toggleExpanded = useCallback(() => {
		setExpandedState(!expandedState);
	}, []);

	const close = useCallback(() => {
		setExpandedState(false);
		const next = new URLSearchParams(params);
		next.delete(PANEL_PARAM);
		next.delete(LEGACY_PANEL_PARAM);
		next.delete(TAB_PARAM);
		setParams(next, { replace: true });
	}, [params, setParams]);

	return {
		isOpen,
		section,
		tab,
		expanded,
		open,
		setSection,
		toggleExpanded,
		close,
	};
}
