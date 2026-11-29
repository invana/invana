/**
 * A place in a Graph, both ways: the engine's place to a Studio path, and a
 * Studio path to the place to put.
 *
 * The engine keeps each person's last place per Graph (`PUT · GET
 * /api/graphs/{graph}/place`) and already reads a gone ref as the section
 * above it; Studio maps sections to its routes and back, nothing more.
 *
 *     navigate(placePath("airways", place));            // null: Explore
 *     placeFromPath("/g/airways/model/guardrails", "");  // {graph: "airways", place: {area: "model", section: "guardrails"}}
 *
 * Both tables are keyed by every section, so a section the engine adds fails
 * the type check here until it has a route.
 */
import type { components } from "@invana-studio/api-client";
import { matchPath } from "react-router";
import { explorePaths } from "../explore/paths";
import { modelPaths } from "../model/paths";

export type Place = components["schemas"]["PlaceOut"];
/** A place without when it was visited: what a search result opens. */
export type PlaceRef = components["schemas"]["PlaceRef"];
export type PlaceIn = components["schemas"]["PlaceIn"];
export type Section = components["schemas"]["Section"];

/** The route pattern of each section; the first match wins in `placeFromPath`. */
const PATTERNS = {
	explore: "/g/:graph/explore",
	board: "/g/:graph/explore/boards/:board",
	global_model: "/g/:graph/model",
	database: "/g/:graph/model/database",
	usage: "/g/:graph/model/usage",
	performance: "/g/:graph/model/performance",
	guardrails: "/g/:graph/model/guardrails",
	model: "/g/:graph/model/models/:model",
	type: "/g/:graph/model/models/:model/types/:type",
	records: "/g/:graph/model/records",
	type_records: "/g/:graph/model/records/:model/:type",
	record: "/g/:graph/model/records/:model/:type/:record",
	loads: "/g/:graph/model/loads",
	load: "/g/:graph/model/loads/:load",
	world: "/g/:graph/model/worlds/:world",
} satisfies Record<Section, string>;

const EXPLORE: ReadonlySet<Section> = new Set(["explore", "board"]);

/** The page's `?world=`, kept on every page but a World's own; none for the default World. */
function withWorld(path: string, place: PlaceRef): string {
	if (place.world.id === null || place.section === "world") return path;
	const sep = path.includes("?") ? "&" : "?";
	return `${path}${sep}world=${encodeURIComponent(place.world.name)}`;
}

/** The path of ``place`` in ``graph``; Explore when there is none, or a ref the section needs is missing. */
export function placePath(
	graph: string,
	place: PlaceRef | null | undefined,
): string {
	if (!place) return explorePaths.home(graph);
	const { model, type, record, board, load } = place;
	const path = ((): string => {
		switch (place.section) {
			case "explore":
				return explorePaths.home(graph);
			case "board":
				return board
					? explorePaths.board(graph, board)
					: explorePaths.home(graph);
			case "global_model":
				return modelPaths.global(graph);
			case "database":
				return modelPaths.database(graph);
			case "usage":
				return modelPaths.usage(graph, model ?? undefined);
			case "performance":
				return modelPaths.performance(graph, model ?? undefined);
			case "guardrails":
				return modelPaths.guardrails(graph);
			case "model":
				return model
					? modelPaths.model(graph, model)
					: modelPaths.global(graph);
			case "type":
				if (model && type) return modelPaths.type(graph, model, type.key);
				return model
					? modelPaths.model(graph, model)
					: modelPaths.global(graph);
			case "records":
				return modelPaths.records(graph);
			case "type_records":
				return model && type
					? modelPaths.records(graph, model, type.name)
					: modelPaths.records(graph);
			case "record":
				if (model && type && record)
					return modelPaths.record(graph, model, type.name, record);
				return model && type
					? modelPaths.records(graph, model, type.name)
					: modelPaths.records(graph);
			case "loads":
				return modelPaths.loads(graph);
			case "load":
				return load ? modelPaths.load(graph, load) : modelPaths.loads(graph);
			case "world":
				return place.world.id === null
					? modelPaths.global(graph)
					: modelPaths.world(graph, place.world.name);
			default: {
				const unmapped: never = place.section;
				return unmapped;
			}
		}
	})();
	return withWorld(path, place);
}

/**
 * The Graph and the place to put for ``pathname``, or null outside a Graph's
 * Explore and Model pages. ``world`` is the World the page reads in; none for
 * the default.
 */
export function placeFromPath(
	pathname: string,
	world?: string,
): { graph: string; place: PlaceIn } | null {
	// Decoded as the router decodes it, so a record key reads as `useParams` reads it.
	const decoded = pathname
		.split("/")
		.map((part) => {
			try {
				return decodeURIComponent(part).replaceAll("/", "%2F");
			} catch {
				return part;
			}
		})
		.join("/");
	for (const [section, pattern] of Object.entries(PATTERNS) as [
		Section,
		string,
	][]) {
		const found = matchPath(pattern, decoded);
		if (!found) continue;
		const { graph = "", ...refs } = found.params;
		const place: PlaceIn = {
			area: EXPLORE.has(section) ? "explore" : "model",
			section,
			...refs,
		};
		if (section !== "world" && world) place.world = world;
		return { graph, place };
	}
	return null;
}
