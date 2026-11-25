/**
 * An Explore board as the kit draws it: the engine's saved board and its read,
 * mapped onto `@invana/boards`' `BoardSpec`, and each canvas panel's graph.
 *
 * Studio formats what the engine answered and derives nothing: read times,
 * `took_ms` and the stale line are the engine's; a value is shown as read,
 * masked ones already masked (`•••`).
 *
 * | Engine panel | Kit panel |
 * |---|---|
 * | canvas | `canvas` (`@invana/canvas-ui/boards`), its graph by `dataRef` |
 * | table | `table`, a row per node, a column per property |
 * | record | `record`, the plan's first start node |
 * | narrative | `narrative`, the assistant's text |
 * | refused or failed | `cannot`: why, and whom to ask |
 */
import type { BoardSpec, PanelSpec, RowSpec } from "@invana/boards";
import type { CanvasPanelKinds } from "@invana/canvas-ui/boards";
import type { GraphData } from "@invana/graph";
import type { BoardOut, BoardRead, EnginePanel, PanelRead } from "./queries";

export type Kinds = CanvasPanelKinds;
export type KitBoard = BoardSpec<Kinds>;
export type Mark = "added" | "changed";

/** What the board needs besides the engine's answer. */
export interface KitContext {
	/** The read on screen, if any. */
	read: BoardRead | undefined;
	/** A read is running: the first draws skeletons, a re-read says so in the footers. */
	reading: boolean;
	/** The viewer's clock, in ms, to tone the read time once past `stale_at`. */
	now: number;
	/** Each node type's key property, by `Model.type`, to label canvas nodes. */
	keys: Map<string, string>;
	/** A model's colour, as `#rrggbb`. */
	colourOf: (model: string) => string | undefined;
	/** Panels a follow-up just added or changed. */
	marks: Record<string, Mark>;
}

/** A canvas panel's `dataRef` and `canvasId`: unique across every open board. */
export const canvasRef = (board: string, panel: string) => `${board}:${panel}`;

/** The action ids a board dispatches. */
export const ACTIONS = {
	refresh: "refresh",
	delete: "delete",
	remove: "remove",
} as const;

const clock = (iso: string) =>
	new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

function ago(iso: string, now: number): string {
	const min = Math.floor((now - Date.parse(iso)) / 60_000);
	if (min < 1) return "just now";
	return min < 60 ? `${min} min ago` : `${Math.floor(min / 60)} h ago`;
}

/** A panel's footer: when its source was read, in which World, how long it took. */
/** A World's name as the picker shows it: the default World is "Default". */
export const worldLabel = (name: string) =>
	name === "default" ? "Default" : name;

/** A panel's footer: when its source was read, in which World, how long it took; a refusal took no time. */
const readLine = (r: PanelRead) =>
	`${clock(r.read_at)} · ${worldLabel(r.world.name)} · ${
		r.status === "ok" ? `${r.took_ms.toLocaleString()} ms` : r.status
	}`;

/** A value as a cell or a record row shows it. */
function shown(value: unknown): string | number {
	if (value === null || value === undefined) return "";
	if (typeof value === "number" || typeof value === "string") return value;
	return typeof value === "boolean" ? String(value) : JSON.stringify(value);
}

function table(r: PanelRead | undefined): Record<string, unknown> {
	const nodes = r?.nodes ?? [];
	const types = new Set(nodes.map((n) => n.type));
	const keys = [...new Set(nodes.flatMap((n) => Object.keys(n.properties)))];
	const columns = [
		...(types.size > 1 ? [{ key: "type", label: "type", mono: true }] : []),
		...keys.map((key) => ({ key, label: key })),
	];
	return {
		columns,
		rows: nodes.map((n) => {
			const row: Record<string, string | number> = { type: n.type };
			for (const k of keys) row[k] = shown(n.properties[k]);
			return row;
		}),
		noun: "records",
	};
}

function record(r: PanelRead | undefined): Record<string, unknown> {
	const node = r?.nodes[0];
	return {
		header: node ? { title: node.type } : undefined,
		rows: Object.entries(node?.properties ?? {}).map(([label, value]) => ({
			label,
			value: String(shown(value)),
		})),
	};
}

/** The canvas styling the engine's names imply: each type in its model's colour, labelled by its key; stitches dashed. */
function styling(r: PanelRead | undefined, ctx: KitContext) {
	const nodeTypes: Record<string, { color?: string; labelKey?: string }> = {};
	for (const type of new Set((r?.nodes ?? []).map((n) => n.type))) {
		const key = ctx.keys.get(type);
		nodeTypes[type] = {
			color: ctx.colourOf(type.split(".")[0] ?? type),
			...(key ? { labelKey: `data.${key}` } : {}),
		};
	}
	const edgeTypes: Record<string, { dashed: boolean }> = {};
	// A model's edge is `Model.edge`; a relationship stitch is its bare name.
	for (const e of r?.edges ?? [])
		if (!e.type.includes(".")) edgeTypes[e.type] = { dashed: true };
	return { nodeTypes, edgeTypes };
}

function kitPanel(
	board: BoardOut,
	p: EnginePanel,
	ctx: KitContext,
	many: boolean,
): PanelSpec<Kinds> {
	const r = ctx.read?.panels.find((x) => x.panel === p.id);
	const sourced = p.kind !== "narrative";
	const base = {
		id: p.id,
		title: p.title || p.kind,
		mark: ctx.marks[p.id],
		actions: many
			? [{ id: ACTIONS.remove, icon: "remove", label: "Remove panel" }]
			: undefined,
		...(sourced
			? {
					footer: ctx.reading && r ? "Reading…" : r ? readLine(r) : "Reading…",
					reading: !r,
				}
			: {}),
	};
	if (r && r.status !== "ok") {
		const ask = r.issue?.ask.length
			? `Ask ${r.issue.ask.join(", ")} for access.`
			: "Ask an admin of this Graph for access.";
		return {
			...base,
			kind: "cannot",
			options: {
				reason: r.issue?.message ?? "This source was not read.",
				remedy: r.status === "refused" ? ask : "Refresh to read it again.",
			},
		} as PanelSpec<Kinds>;
	}
	switch (p.kind) {
		case "canvas":
			return {
				...base,
				kind: "canvas",
				flush: true,
				grow: 2,
				options: {
					dataRef: canvasRef(board.id, p.id),
					canvasId: canvasRef(board.id, p.id),
					styling: styling(r, ctx),
				},
			} as PanelSpec<Kinds>;
		case "table":
			return {
				...base,
				kind: "table",
				flush: true,
				options: table(r),
			} as PanelSpec<Kinds>;
		case "record":
			return {
				...base,
				kind: "record",
				options: record(r),
			} as PanelSpec<Kinds>;
		default:
			return {
				...base,
				kind: "narrative",
				options: { text: String(p.options?.text ?? "") },
			} as PanelSpec<Kinds>;
	}
}

/** The engine's board and its read as the kit's `BoardSpec`. */
export function toKitBoard(board: BoardOut, ctx: KitContext): KitBoard {
	const { read, now } = ctx;
	const many = board.spec.rows.flatMap((r) => r.panels).length > 1;
	const stale = read ? now > Date.parse(read.stale_at) : false;
	const elsewhere = read && read.world.name !== board.world.name;
	return {
		title: board.title,
		header: {
			crumbs: [board.title],
			chips: [
				{
					label: elsewhere
						? `Read in ${worldLabel(read.world.name)}; made in ${worldLabel(board.world.name)}`
						: worldLabel(read?.world.name ?? board.world.name),
					variant: "outline",
				},
				read && !ctx.reading
					? {
							label: `Read ${clock(read.read_at)} · ${ago(read.read_at, now)}`,
							tone: stale ? "warning" : "muted",
						}
					: { label: "Reading…", tone: "running" },
			],
			actions: [
				{
					id: ACTIONS.refresh,
					label: "Refresh",
					icon: "refresh",
					variant: "outline",
					disabled: ctx.reading,
				},
				{
					id: ACTIONS.delete,
					label: "Delete board",
					icon: "delete",
					variant: "ghost",
				},
			],
		},
		rows: board.spec.rows.map(
			(row): RowSpec<Kinds> => ({
				// A canvas has no height of its own: its row fills, unless the spec gave it one.
				...(row.fill ||
				(!row.height && row.panels.some((p) => p.kind === "canvas"))
					? { fill: true }
					: {}),
				...(row.height ? { height: row.height } : {}),
				panels: row.panels.map((p) => kitPanel(board, p, ctx, many)),
			}),
		),
	};
}

/** A canvas panel's graph, from its read: nodes typed `Model.type`, their properties as data. */
export function graphOf(r: PanelRead | undefined): GraphData | undefined {
	if (r?.status !== "ok") return undefined;
	return {
		nodes: r.nodes.map((n) => ({ id: n.id, type: n.type, data: n.properties })),
		edges: r.edges.map((e) => ({
			id: e.id,
			source: e.source,
			target: e.target,
			type: e.type,
		})),
	} as GraphData;
}
