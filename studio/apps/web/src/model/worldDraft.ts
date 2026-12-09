/**
 * A World as the World dialog edits it: every tab writes one `Draft`, and the
 * dialog sends it whole, to save it or to have the engine count it.
 *
 * | Export | Is |
 * |---|---|
 * | `Draft` | the form: names, models, hidden types, fields, window, box, regions, conditions, neighbourhood |
 * | `draftOf` | a stored World as a draft, or an empty one |
 * | `bodyOf` | a draft as the body the engine takes (create, change or preview) |
 * | `shownTypes` | the node and edge types a draft shows: its seen models' active types, less the hidden |
 */
import type { Condition } from "@invana/forms";
import type { components } from "@invana-studio/api-client";
import type {
	ModelInfo,
	WorldField,
	WorldInput,
	WorldSummary,
} from "./queries";

export type Hidden = { model: string; type: string };
export type Neighbourhood = components["schemas"]["NeighbourhoodIn-Input"];
type Shape =
	| components["schemas"]["NodeTypeOut"]
	| components["schemas"]["EdgeTypeOut"];

export interface Draft {
	name: string;
	description: string;
	models: string[];
	hidden: Hidden[];
	fields: WorldField[];
	window: { from: string; to: string }; // whole days, UTC
	box: Record<"south" | "west" | "north" | "east", string>;
	regions: string; // comma-separated
	includeMissing: boolean;
	conditions: Record<string, Condition>; // Model.type → its condition
	neighbourhood: Neighbourhood | null;
}

export const sameType = (a: Hidden) => (b: Hidden) =>
	a.model === b.model && a.type === b.type;

const day = (at: string | null | undefined) => (at ? at.slice(0, 10) : "");
const edge = (v: number | undefined) => (v === undefined ? "" : String(v));

export function draftOf(world?: WorldSummary): Draft {
	const [south, west, north, east] = world?.bbox ?? [];
	return {
		name: world?.name ?? "",
		description: world?.description ?? "",
		models: world?.models ?? [],
		hidden: world?.hidden.map(({ model, type }) => ({ model, type })) ?? [],
		fields:
			world?.fields
				.filter((f) => f.ok)
				.map(({ model, type, field, property }) => ({
					model,
					type,
					field,
					property,
				})) ?? [],
		window: { from: day(world?.window_from), to: day(world?.window_to) },
		box: {
			south: edge(south),
			west: edge(west),
			north: edge(north),
			east: edge(east),
		},
		regions: world?.regions.join(", ") ?? "",
		includeMissing: world?.include_missing ?? false,
		conditions: (world?.conditions ?? {}) as Record<string, Condition>,
		neighbourhood: world?.neighbourhood ?? null,
	};
}

/** A node picked in Explore as a neighbourhood's seed: its type, and its key's value. */
export interface WorldSeed {
	model: string;
	type: string; // the node type's name in its model
	key: string; // the type's key property
	value: string | number;
	via: string[]; // the edge types offered first, `Model.edge`
}

/** A new World grown from ``seed``: its model, the seed by its key, 1 hop both ways, named after the node. */
export function draftAround(seed: WorldSeed): Draft {
	const slug = String(seed.value)
		.toLowerCase()
		.replace(/[^a-z0-9_-]+/g, "-")
		.replace(/^-+|-+$/g, "")
		.slice(0, 50);
	return {
		...draftOf(),
		name: slug ? `around-${slug}` : "",
		models: [seed.model],
		neighbourhood: {
			seed: {
				type: `${seed.model}.${seed.type}`,
				where: { property: seed.key, op: "eq", value: seed.value },
			},
			hops: 1,
			direction: "both",
			via: seed.via,
		},
	};
}

/** Whether ``d`` has a field of one of ``kinds``. */
export const hasField = (d: Draft, ...kinds: WorldField["field"][]) =>
	d.fields.some((f) => kinds.includes(f.field));

export function bodyOf(d: Draft): WorldInput {
	const edges = [d.box.south, d.box.west, d.box.north, d.box.east];
	return {
		name: d.name.trim(),
		description: d.description,
		models: d.models,
		hidden: d.hidden,
		fields: d.fields,
		window_from:
			hasField(d, "time", "time_end") && d.window.from
				? `${d.window.from}T00:00:00Z`
				: null,
		window_to:
			hasField(d, "time", "time_start") && d.window.to
				? `${d.window.to}T23:59:59Z`
				: null,
		bbox: edges.every((v) => v !== "") ? edges.map(Number) : null,
		regions: hasField(d, "region")
			? d.regions
					.split(",")
					.map((r) => r.trim())
					.filter(Boolean)
			: [],
		include_missing: d.includeMissing,
		conditions: d.conditions,
		neighbourhood: d.neighbourhood,
	};
}

export interface ShownType {
	model: string;
	name: string; // the type's own name
	kind: "node" | "edge";
	shape: Shape;
}

/** The types ``d`` shows: each seen model's active types, less the hidden ones and the edge types touching them. */
export function shownTypes(d: Draft, published: ModelInfo[]): ShownType[] {
	return published
		.filter((m) => d.models.includes(m.name))
		.flatMap((m) => {
			const hidden = (type: string) =>
				d.hidden.some(sameType({ model: m.name, type }));
			const nodes = (m.active_version?.node_types ?? []).filter(
				(t) => !hidden(t.name),
			);
			const shown = new Set(nodes.map((t) => t.name));
			const edges = (m.active_version?.edge_types ?? []).filter(
				(e) => !hidden(e.name) && shown.has(e.source) && shown.has(e.target),
			);
			return [
				...nodes.map((shape) => ({
					model: m.name,
					name: shape.name,
					kind: "node" as const,
					shape,
				})),
				...edges.map((shape) => ({
					model: m.name,
					name: shape.name,
					kind: "edge" as const,
					shape,
				})),
			];
		});
}
