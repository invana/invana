/**
 * Models as `<ModellerApp>` data: each model a frame of its node types, its
 * edge types inside the frame. The board owns the drawing, the Detail levels
 * and the schema cards; this only maps the engine's shapes onto it.
 *
 * | Engine | Board |
 * |---|---|
 * | a model | a `SCHEMA_FRAME_TYPE` node, `hue` from its name |
 * | a node type | a `SchemaTypeData` node in its model's frame: `Model.type` |
 * | its icon | `data.icon`, `lucide/<name>` from the type icon set; none set: left out, the board draws the hexagon |
 * | a property | a schema card row; `key` is its identity |
 * | an edge type | an edge between two node types |
 * | `extends` | a heavier edge from the subtype to its parent, labelled `extends` |
 * | `abstract` | the `abstract` badge on its card |
 * | a type the draft adds / changes | `data.change` `added` / `changed`: the card's mark |
 * | an inherited property | a schema card row after its own, its type marked `inherited` |
 */
import {
	MODELLER_LENS_HIDDEN_EDGE,
	SCHEMA_FRAME_TYPE,
	typeIconId,
} from "@invana/canvas-ui";
import type { GraphData } from "@invana/graph";
import type {
	Change,
	ModelInfo,
	StitchInfo,
	VersionContent,
	WorldInfo,
} from "./queries";
import { changeOf } from "./staged";
import { versionMeta } from "./versionMeta";

/** A node type's icon as the board takes it (`data.icon`); none set: nothing, so the board draws the hexagon. */
const iconOf = (icon: string | null | undefined) =>
	icon ? { icon: typeIconId(icon) } : {};

/** The id a node type has on the board. */
export const typeId = (model: string, type: string) => `${model}.${type}`;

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
	staged?: Change[],
): GraphData {
	const { hue } = model;
	// The draft's marks: only while the board draws the draft.
	const marks =
		model.draft_version && version === model.draft_version ? staged : undefined;
	const nodes = version.node_types.map((t) => ({
		id: typeId(model.name, t.name),
		type: typeId(model.name, t.name),
		...(framed ? { parentId: `model:${model.name}` } : {}),
		data: {
			label: t.name,
			description: t.description,
			...(framed ? { frame: model.name } : {}),
			hue,
			...iconOf(t.icon),
			...(t.abstract ? { badge: "abstract" } : {}),
			...(changeOf(marks, t.name) ? { change: changeOf(marks, t.name) } : {}),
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

/** Every model framed, for the global model, with the stitches between them; `staged` (by model) marks what each draft adds or changes. */
export function globalBoard(
	models: ModelInfo[],
	stitches: StitchInfo[] = [],
	staged?: Map<string, Change[]>,
): GraphData {
	const all: GraphData = { nodes: [], edges: [] } as unknown as GraphData;
	for (const model of models) {
		const version = drawnVersion(model);
		all.nodes.push({
			id: `model:${model.name}`,
			type: SCHEMA_FRAME_TYPE,
			data: {
				name: model.name,
				hue: model.hue,
				// The tree's own words for the versions, as the frame's note.
				...(model.active || model.draft
					? { version: versionMeta(model).meta }
					: {}),
			},
		} as never);
		if (!version) continue;
		const part = typesOf(model, version, true, staged?.get(model.name));
		all.nodes.push(...part.nodes);
		all.edges.push(...part.edges);
	}
	// A stitch with an end gone from its model has nothing to join: it is in the tree, not on the canvas.
	const drawn = new Set(all.nodes.map((n) => String(n.id)));
	for (const s of stitches) {
		if (
			s.gone ||
			!drawn.has(typeId(s.from_model, s.from_type)) ||
			!drawn.has(typeId(s.to_model, s.to_type))
		)
			continue;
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
	}
	return all;
}

/** One model's types with no frame; `staged` (its draft's changes) marks the types the draft adds or changes. */
export function modelBoard(model: ModelInfo, staged?: Change[]): GraphData {
	const version = drawnVersion(model);
	return version
		? typesOf(model, version, false, staged)
		: ({ nodes: [], edges: [] } as unknown as GraphData);
}

/** The engine's count of one type's records, or edges, inside a World. */
interface Counted {
	model: string;
	type: string;
	count: number;
}

/**
 * A World's lens as `<ModellerApp variant="lens">` data: each type it sees a
 * circle named `type · count` (the engine's count inside the World, formatted,
 * never summed), each type it hides `type · hidden` with `data.hidden`, joined
 * to what it sees by its model's edge types drawn as `MODELLER_LENS_HIDDEN_EDGE`.
 *
 * | Engine | Lens |
 * |---|---|
 * | a seen model's active node type (`world.lens`) | a circle in the model's hue, `airport · 1,204` |
 * | its edge type | an edge, `route · 41,250` when the engine counted it |
 * | a stitch between two seen types | an edge, named |
 * | a hidden type (`world.hidden`) | a dashed ring, `Source · hidden`, its icon muted; no hue |
 * | an edge type with one end hidden (from `all`, the global model) | a dashed, faint edge |
 */
export function lensBoard(
	world: WorldInfo,
	all: ModelInfo[],
	records: readonly Counted[],
	edges: readonly Counted[],
): GraphData {
	const counted = (list: readonly Counted[], model: string, type: string) =>
		list.find((c) => c.model === model && c.type === type)?.count;
	const named = (name: string, n: number | undefined) =>
		n === undefined ? name : `${name} · ${n.toLocaleString()}`;
	const lens: GraphData = { nodes: [], edges: [] } as unknown as GraphData;
	for (const model of world.lens.models) {
		const version = model.active_version;
		if (!version) continue;
		for (const t of version.node_types)
			lens.nodes.push({
				id: typeId(model.name, t.name),
				type: "type",
				data: {
					label: named(t.name, counted(records, model.name, t.name)),
					hue: model.hue,
					...iconOf(t.icon),
				},
			} as never);
		for (const e of version.edge_types)
			lens.edges.push({
				id: `${model.name}.${e.name}`,
				type: "edge",
				source: typeId(model.name, e.source),
				target: typeId(model.name, e.target),
				data: { label: named(e.type, counted(edges, model.name, e.name)) },
			} as never);
	}
	const seen = new Set(lens.nodes.map((n) => String(n.id)));
	for (const s of world.lens.stitches) {
		const from = typeId(s.from_model, s.from_type);
		const to = typeId(s.to_model, s.to_type);
		if (s.gone || !seen.has(from) || !seen.has(to)) continue;
		lens.edges.push({
			id: `stitch:${s.id}`,
			type: "edge",
			source: from,
			target: to,
			data: {
				label:
					s.kind === "anchor"
						? `${s.from_property} = ${s.to_property}`
						: s.name,
			},
		} as never);
	}
	// A hidden node type is drawn so the lens says what it leaves out; a hidden edge type is not.
	const hidden = world.hidden.filter((h) => h.kind === "node");
	const iconIn = (model: string, type: string) =>
		all
			.find((m) => m.name === model)
			?.active_version?.node_types.find((t) => t.name === type)?.icon;
	for (const h of hidden)
		lens.nodes.push({
			id: typeId(h.model, h.type),
			type: "type",
			data: {
				label: `${h.type} · hidden`,
				hidden: true,
				...iconOf(iconIn(h.model, h.type)),
			},
		} as never);
	const gone = new Set(hidden.map((h) => typeId(h.model, h.type)));
	for (const model of all) {
		const version = model.active_version;
		if (!version) continue;
		for (const e of version.edge_types) {
			const from = typeId(model.name, e.source);
			const to = typeId(model.name, e.target);
			if (
				!(gone.has(from) && seen.has(to)) &&
				!(gone.has(to) && seen.has(from))
			)
				continue;
			lens.edges.push({
				id: `hidden:${model.name}.${e.name}`,
				type: MODELLER_LENS_HIDDEN_EDGE,
				source: from,
				target: to,
				data: { label: e.type },
			} as never);
		}
	}
	return lens;
}
