/**
 * Models as `<ModellerApp>` data: each model a frame of its node types, its
 * edge types inside the frame. The board owns the drawing, the Detail levels
 * and the schema cards; this only maps the engine's shapes onto it.
 *
 * | Engine | Board |
 * |---|---|
 * | a model | a `SCHEMA_FRAME_TYPE` node, `hue` from its name |
 * | a node type | a `SchemaTypeData` node in its model's frame: `Model.type` |
 * | a property | a schema card row; `key` is its identity |
 * | an edge type | an edge between two node types |
 * | `extends` | a heavier edge from the subtype to its parent, labelled `extends` |
 * | `abstract` | the `abstract` badge on its card |
 * | an inherited property | a schema card row after its own, its type marked `inherited` |
 */
import { SCHEMA_FRAME_TYPE } from "@invana/canvas-ui";
import type { GraphData } from "@invana/graph";
import type { ModelInfo, StitchInfo, VersionContent } from "./queries";

/** The id a node type has on the board. */
export const typeId = (model: string, type: string) => `${model}.${type}`;

/** A model's slot in the theme's categorical ramp, `1`–`8`, by its name, so it keeps its colour. */
export function hueOf(name: string): number {
	let hash = 0;
	for (const char of name) hash = (hash * 31 + char.charCodeAt(0)) >>> 0;
	return (hash % 8) + 1;
}

/** The version a board draws for a model: its draft while one is open, else the active one. */
export const drawnVersion = (model: ModelInfo): VersionContent | null =>
	model.draft_version ?? model.active_version ?? null;

/** How `extends` is drawn: heavier than an edge type, with a larger head, so a hierarchy reads at a glance. */
const EXTENDS_STYLE = {
	strokeWidth: 2.5,
	arrowTargetShape: "triangle",
	arrowTargetSize: 12,
};

function typesOf(
	model: ModelInfo,
	version: VersionContent,
	framed: boolean,
): GraphData {
	const hue = hueOf(model.name);
	const nodes = version.node_types.map((t) => ({
		id: typeId(model.name, t.name),
		type: typeId(model.name, t.name),
		...(framed ? { parentId: `model:${model.name}` } : {}),
		data: {
			label: t.name,
			description: t.description,
			icon: "lucide/box",
			...(framed ? { frame: model.name } : {}),
			hue,
			...(t.abstract ? { badge: "abstract" } : {}),
			properties: [
				...t.properties.map((p) => ({
					name: p.name,
					type: p.range ?? "string",
					...(p.key ? { identity: true } : {}),
				})),
				...t.inherited.map(({ property: p }) => ({
					name: p.name,
					type: `${p.range ?? "string"} · inherited`,
					...(p.key ? { identity: true } : {}),
				})),
			],
		},
	}));
	const parents = version.node_types
		.filter((t) => t.extends)
		.map((t) => ({
			id: `extends:${model.name}.${t.name}`,
			type: "extends",
			source: typeId(model.name, t.name),
			target: typeId(model.name, t.extends as string),
			style: EXTENDS_STYLE,
			data: {
				kind: "edge",
				rows: [{ label: "kind", value: `${t.name} extends ${t.extends}` }],
			},
		}));
	const edges = version.edge_types.map((e) => ({
		id: `${model.name}.${e.name}`,
		type: e.type,
		source: typeId(model.name, e.source),
		target: typeId(model.name, e.target),
		data: {
			kind: "edge",
			description: e.description,
			rows: [{ label: "kind", value: `${model.name} edge type` }],
		},
	}));
	return { nodes, edges: [...edges, ...parents] } as unknown as GraphData;
}

/** How a stitch is drawn: dashed, the only edges that cross frames. */
const STITCH_DASH = [6, 4];

/** Every model framed, for the global model, with the stitches between them. */
export function globalBoard(
	models: ModelInfo[],
	stitches: StitchInfo[] = [],
): GraphData {
	const all: GraphData = { nodes: [], edges: [] } as unknown as GraphData;
	for (const model of models) {
		const version = drawnVersion(model);
		all.nodes.push({
			id: `model:${model.name}`,
			type: SCHEMA_FRAME_TYPE,
			data: { name: model.name, hue: hueOf(model.name) },
		} as never);
		if (!version) continue;
		const part = typesOf(model, version, true);
		all.nodes.push(...part.nodes);
		all.edges.push(...part.edges);
	}
	for (const s of stitches)
		all.edges.push({
			id: `stitch:${s.id}`,
			type:
				s.kind === "anchor" ? `${s.from_property} = ${s.to_property}` : s.name,
			source: typeId(s.from_model, s.from_type),
			target: typeId(s.to_model, s.to_type),
			style: { strokeDashArray: STITCH_DASH },
			data: {
				kind: "edge",
				rows: [{ label: "kind", value: `${s.kind} stitch` }],
			},
		} as never);
	return all;
}

/** One model's types with no frame. */
export function modelBoard(model: ModelInfo): GraphData {
	const version = drawnVersion(model);
	return version
		? typesOf(model, version, false)
		: ({ nodes: [], edges: [] } as unknown as GraphData);
}
