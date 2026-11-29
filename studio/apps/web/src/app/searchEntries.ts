/**
 * Search's logic, apart from its drawing: the filters and their prefixes, what
 * an engine item opens, the pages and Settings sections Studio finds itself,
 * and how the list is laid out.
 *
 * The engine (`GET /api/me/search`) answers recent work, ranked results and
 * every kind's count; Studio adds its own views and Settings sections, matched
 * by name, and never reorders what the engine ranked.
 *
 *     readPrefix("b: hub");               // {filter: "board", q: "hub"}
 *     jumpBackIn(recent, "/g/airways/model"); // the first four not the page open
 */
import type { components, paths } from "@invana-studio/api-client";
import { explorePaths } from "../explore/paths";
import { modelPaths } from "../model/paths";
import { SETTINGS_SECTIONS } from "../settings/sections";
import { placePath } from "./place";

export type SearchOut = components["schemas"]["SearchOut"];
export type SearchItemInfo = components["schemas"]["SearchItem"];
export type SearchSuggestion = components["schemas"]["SearchSuggestion"];
export type SearchKind = components["schemas"]["SearchKind"];
export type PreviewInfo = components["schemas"]["PreviewOut"];
/** What `GET /api/graphs/{graph}/preview` takes: the item's kind and the refs of its place. */
export type PreviewQuery = NonNullable<
	paths["/api/graphs/{graph}/preview"]["get"]["parameters"]["query"]
>;

/** A filter: one kind, or Studio's own views and Settings. */
export type Filter =
	| "all"
	| "model"
	| "type"
	| "property"
	| "board"
	| "graph"
	| "world"
	| "load"
	| "view"
	| "settings";

export const FILTERS: { value: Filter; label: string; prefix?: string }[] = [
	{ value: "all", label: "All" },
	{ value: "model", label: "Models", prefix: "m:" },
	{ value: "type", label: "Types", prefix: "t:" },
	{ value: "property", label: "Properties", prefix: "p:" },
	{ value: "board", label: "Boards", prefix: "b:" },
	{ value: "graph", label: "Graphs", prefix: "g:" },
	{ value: "world", label: "Worlds", prefix: "w:" },
	{ value: "load", label: "Loads", prefix: "l:" },
	{ value: "view", label: "Views", prefix: "v:" },
	{ value: "settings", label: "Settings", prefix: "s:" },
];

/** The filters the engine answers; Views and Settings are Studio's own. */
export const ENGINE_KINDS: ReadonlySet<Filter> = new Set([
	"model",
	"type",
	"property",
	"board",
	"graph",
	"world",
	"load",
]);

/** One thing in the list: an engine item, a page or a Settings section. */
export interface Entry {
	/** Unique in the list: what the dialog highlights and selects by. */
	value: string;
	kind: SearchKind | "settings";
	name: string;
	detail: string;
	/** The page it opens; a Settings entry opens its section instead. */
	path?: string;
	settings?: string;
	/** The engine's item, for its pin and when it was opened. */
	item?: SearchItemInfo;
	/** The place's section, for its icon. */
	section?: string;
	/** Where its preview is read; none for a Settings section. */
	preview?: { graph: string; query: PreviewQuery };
}

/** The filter a prefix at the start picks (`b:` Boards), and the text after it; null when there is none. */
export function readPrefix(text: string): { filter: Filter; q: string } | null {
	const found = /^([a-z]):\s?/.exec(text);
	if (!found) return null;
	const filter = FILTERS.find((f) => f.prefix === `${found[1]}:`);
	return filter
		? { filter: filter.value, q: text.slice(found[0].length) }
		: null;
}

/** An engine item as an entry: it opens its place, or the Graph's Explore when it has none. */
export function fromItem(item: SearchItemInfo): Entry {
	return {
		value: `${item.graph}/${item.item ?? `${item.kind}:${item.name}`}`,
		kind: item.kind,
		name: item.name,
		detail: item.detail,
		path: placePath(item.graph, item.place),
		item,
		section: item.place?.section,
		preview: previewOf(item),
	};
}

/** The preview an engine item reads: its kind and the refs of its place; none when a ref is missing. */
export function previewOf(item: SearchItemInfo): Entry["preview"] {
	const place = item.place;
	const model = place?.model ?? undefined;
	const type = place?.type?.key;
	const query: PreviewQuery | undefined = ((): PreviewQuery | undefined => {
		switch (item.kind) {
			case "graph":
				return { kind: "graph" };
			case "model":
				return model ? { kind: "model", model } : undefined;
			case "type":
				return model && type ? { kind: "type", model, type } : undefined;
			case "property": {
				const property = item.name.split(".").slice(1).join(".");
				return model && type
					? { kind: "property", model, type, property }
					: undefined;
			}
			case "record":
				return model && type
					? { kind: "record", model, type, record: place?.record ?? undefined }
					: undefined;
			case "board":
				return place?.board ? { kind: "board", board: place.board } : undefined;
			case "load":
				return place?.load ? { kind: "load", load: place.load } : undefined;
			case "world":
				return { kind: "world", world: place?.world.name ?? "default" };
			case "view":
				return { kind: "view", section: place?.section };
		}
	})();
	return query ? { graph: item.graph, query } : undefined;
}

/** A suggestion as an entry: a draft to publish, or a load that failed. */
export function fromSuggestion(s: SearchSuggestion): Entry {
	const draft = s.kind === "draft";
	const changes = s.changes ?? 0;
	return {
		value: `${s.graph}/suggested:${s.kind}:${s.title}`,
		kind: draft ? "model" : "load",
		name: draft
			? `Publish ${changes} change${changes === 1 ? "" : "s"}`
			: `${s.title} failed`,
		detail: draft ? `${s.title} · draft` : `${s.graph} › Loads`,
		path: placePath(s.graph, s.place),
		section: draft ? "draft" : "load_failed",
		preview: draft
			? { graph: s.graph, query: { kind: "draft", model: s.title } }
			: s.place.load
				? { graph: s.graph, query: { kind: "load", load: s.place.load } }
				: undefined,
	};
}

/** The open Graph's pages, as search finds them by name. */
export function views(graph: string): Entry[] {
	const pages: [string, string, string][] = [
		["Explore", "explore", explorePaths.home(graph)],
		["Global model", "global_model", modelPaths.global(graph)],
		["Records", "records", modelPaths.records(graph)],
		["Loads", "loads", modelPaths.loads(graph)],
		["Worlds", "world", modelPaths.world(graph, "default")],
		["Guardrails", "guardrails", modelPaths.guardrails(graph)],
		["Database", "database", modelPaths.database(graph)],
		["Usage", "usage", modelPaths.usage(graph)],
		["Performance", "performance", modelPaths.performance(graph)],
	];
	return pages.map(([name, section, path]) => ({
		value: `${graph}/page:${section}`,
		kind: "view",
		name,
		detail: graph,
		path,
		section,
		preview: { graph, query: { kind: "view", section } },
	}));
}

/** Settings' sections, as search finds them by name. */
export function settingsEntries(): Entry[] {
	return SETTINGS_SECTIONS.map((s) => ({
		value: `settings:${s.key}`,
		kind: "settings",
		name: s.label,
		detail: "Settings",
		settings: s.key,
	}));
}

/** ``entries`` whose name holds ``q``, ignoring case; all of them for an empty ``q``. */
export function byName(entries: Entry[], q: string): Entry[] {
	const needle = q.trim().toLowerCase();
	return needle
		? entries.filter((e) => e.name.toLowerCase().includes(needle))
		: entries;
}

/** Jump back in: the first four recent items that are not the page open (``here``, a pathname). */
export function jumpBackIn(recent: Entry[], here: string): Entry[] {
	return recent.filter((e) => e.path?.split("?")[0] !== here).slice(0, 4);
}

/** The headings results are grouped under, in order, and the kinds each holds. */
export const GROUPS: { heading: string; kinds: Entry["kind"][] }[] = [
	{ heading: "Model", kinds: ["model", "type", "property"] },
	{ heading: "Explore", kinds: ["board"] },
	{ heading: "Graphs", kinds: ["graph"] },
	{ heading: "Govern", kinds: ["world"] },
	{ heading: "Data", kinds: ["load", "record"] },
	{ heading: "Views", kinds: ["view"] },
	{ heading: "Settings", kinds: ["settings"] },
];

/** Typed results: the first as the Top hit, the rest under their headings, the engine's order kept. */
export function grouped(entries: Entry[]): {
	top: Entry | null;
	groups: { heading: string; entries: Entry[] }[];
} {
	const [top = null, ...rest] = entries;
	const groups = GROUPS.map((g) => ({
		heading: g.heading,
		entries: rest.filter((e) => g.kinds.includes(e.kind)),
	})).filter((g) => g.entries.length);
	return { top, groups };
}
