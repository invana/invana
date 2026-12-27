/**
 * An Explore board as the kit draws it: the engine's saved board and its read,
 * mapped onto `@invana/boards`' `BoardSpec`, and each canvas panel's graph.
 *
 * Studio formats what the engine answered and derives nothing: read times,
 * `took_ms` and the stale line are the engine's; a value is shown as read.
 *
 * | Engine panel | Kit panel |
 * |---|---|
 * | canvas | `canvas` (`@invana/canvas-ui/app-panels`), its graph by `dataRef` |
 * | table | `table`, a row per node, a column per property |
 * | record | `record`, the plan's first start node |
 * | metric | `grid`, a tile per measure |
 * | ranked | `ranked`, a row per group by the ordering measure |
 * | bars | `bars`, a group per bar, a series per measure |
 * | timeseries | `timeseries`, a series per measure over the date buckets |
 * | narrative | `narrative`, the assistant's text; a reference `{panel#n.measure}` is a figure, the engine's value |
 * | an aggregate with no rows | `cannot`: nothing matched |
 * | refused or failed | `cannot`: why, and whom to ask |
 */
import type { BoardSpec, PanelSpec, RowSpec } from "@invana/boards";
import type { AppPanelKinds } from "@invana/canvas-ui/app-panels";
import type { GraphData } from "@invana/graph";
import type { WorldDefinitionData } from "@invana/ui";
import type {
	BoardOut,
	BoardRead,
	EnginePanel,
	PanelRead,
	RefRead,
} from "./queries";

export type Kinds = AppPanelKinds;
export type KitBoard = BoardSpec<Kinds>;
export type Mark = "added" | "changed";

/** What the board needs besides the engine's answer. */
export interface KitContext {
	/** The read on screen, if any. */
	read: BoardRead | undefined;
	/** A read is running: the first draws skeletons, a re-read says so in the footers. */
	reading: boolean;
	/** The viewer's clock, in ms, to mark the read times once they are stale. */
	now: number;
	/** Each node type's key property, by `Model.type`, to label canvas nodes. */
	keys: Map<string, string>;
	/** A model's colour, as `#rrggbb`. */
	colourOf: (model: string) => string | undefined;
	/** Panels a follow-up just added or changed. */
	marks: Record<string, Mark>;
	/** The definition of the World the boards are read in, once read; the header's chip opens it. */
	world?: WorldDefinitionData;
	/** A Story is playing: the panel in focus and the engine's ids of the records lit there. */
	story?: { panel: string; lit: string[] };
}

/** A canvas panel's `dataRef` and `canvasId`: unique across every open board. */
export const canvasRef = (board: string, panel: string) => `${board}:${panel}`;

/** What the board's ⋯ menu offers, dispatched as `ACTIONS.menu` with `{ option }`. */
export const BOARD_MENU = {
	fork: "fork",
	rename: "rename",
	delete: "delete",
} as const;

/** The action ids a board dispatches. */
export const ACTIONS = {
	refresh: "refresh",
	menu: "board-menu",
	remove: "remove",
	story: "story",
	readFrom: "read-from",
	/** The World chip's link: open the board's World in Model. */
	openWorld: "open-world",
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

/** What to do about a panel that did not fill, by the engine's code, in the spec's words (`exceptions.md` › Explore). */
export function remedyOf(
	status: "refused" | "failed",
	code: string | undefined,
): string {
	if (code === "plan.timeout") return "Narrow it, or refresh to read it again.";
	if (code === "plan.out_of_world")
		return "The board's World leaves this out: ask in a board of another World, or open its policy in Access.";
	if (code === "source_unavailable")
		return "The Graph's database is down; Retry above.";
	if (status === "refused") return "Ask the assistant to change this panel.";
	return "Refresh to read it again.";
}

/** A panel's footer: when its source was read, in which World, how long it took; a refusal took no time. */
const readLine = (r: PanelRead) =>
	`${clock(r.read_at)} · ${worldLabel(r.world.name)} · ${
		r.status === "ok" ? `${r.took_ms.toLocaleString()} ms` : r.status
	}`;

/** What a read used that is deprecated, as its footer warns of it: `reads Airport, deprecated`. */
const deprecatedLine = (r: PanelRead | undefined) =>
	r?.deprecated?.length
		? `reads ${r.deprecated.map((d) => d.split(".").slice(1).join(".")).join(", ")}, deprecated`
		: undefined;

/**
 * How long ago a panel was read, once that is longer than the engine lets a read stand (its `stale_at`
 * less its `read_at`); a follow-up reads some panels again, so each is told by its own time.
 */
function staleLine(r: PanelRead, read: BoardRead, now: number) {
	const stands = Date.parse(read.stale_at) - Date.parse(read.read_at);
	return now > Date.parse(r.read_at) + stands ? ago(r.read_at, now) : undefined;
}

/** What a panel's footer warns of: an old read, a deprecated type. */
const warningOf = (r: PanelRead | undefined, ctx: KitContext) =>
	[
		r && ctx.read && !ctx.reading ? staleLine(r, ctx.read, ctx.now) : undefined,
		deprecatedLine(r),
	]
		.filter(Boolean)
		.join(" · ") || undefined;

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

/** The map panel's basemap from the engine's `map_basemap`: a URL is a style, still tinted with the theme. */
function basemapOf(setting: string | null | undefined) {
	if (setting === "none") return { basemap: "none" };
	if (!setting || setting === "themed") return { basemap: "themed" };
	return { basemap: "themed", styleUrl: setting };
}

/** A table's rows lit: the engine's record ids as the positions the table draws them at. */
function highlightRows(r: PanelRead | undefined, lit: string[]) {
	if (!r || !lit.length) return {};
	const at = new Set(lit);
	const rows = r.nodes.flatMap((n, i) => (at.has(n.id) ? [i] : []));
	return rows.length ? { highlight: rows } : {};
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

type AggregateSource = Extract<
	NonNullable<EnginePanel["source"]>,
	{ kind: "aggregate" }
>;

const aggregateOf = (p: EnginePanel): AggregateSource | undefined =>
	p.source?.kind === "aggregate" ? p.source : undefined;

/** A measure as a figure shows it; the engine's number, only formatted. */
const figure = (v: number | string | null | undefined) =>
	v === null || v === undefined
		? "—"
		: typeof v === "number"
			? v.toLocaleString(undefined, { maximumFractionDigits: 2 })
			: v;

/** A measure's name as a label: `routes_out` is "routes out". */
const nameOf = (name: string) => name.replace(/[_-]/g, " ");

/** A group as a label; a date bucket shows as far as its grain. */
function groupLabel(group: unknown, bucket?: string | null): string {
	if (group === null || group === undefined) return "—";
	const text = String(group);
	if (bucket === "year") return text.slice(0, 4);
	return bucket === "month" ? text.slice(0, 7) : text;
}

/** The measure a ranked list is ordered by: the ordering one, else the first. */
function ranking(source: AggregateSource): string | undefined {
	const by = source.order?.by;
	return by && by !== "group" ? by : source.measures[0]?.name;
}

/** The kit's options for a figure panel, from the engine's rows. */
function figureOptions(
	p: EnginePanel,
	source: AggregateSource,
	r: PanelRead,
	lit: string[],
): { kind: string; options: Record<string, unknown> } {
	const bucket = source.group_by?.bucket;
	const label = (g: unknown) => groupLabel(g, bucket);
	switch (p.kind) {
		case "metric":
			return {
				kind: "grid",
				options: {
					tiles: source.measures.map((m) => ({
						label: nameOf(m.name),
						value: figure(r.rows[0]?.measures[m.name]),
					})),
				},
			};
		case "ranked": {
			const by = ranking(source) ?? "";
			return {
				kind: "ranked",
				options: {
					items: r.rows.map((row) => ({
						label: label(row.group),
						value: row.measures[by] ?? 0,
						display: figure(row.measures[by]),
					})),
				},
			};
		}
		case "bars":
			return {
				kind: "bars",
				options: {
					groups: r.rows.map((row) => label(row.group)),
					...(lit.length
						? {
								highlight: r.rows
									.map((row) =>
										lit.includes(String(row.group)) ? label(row.group) : "",
									)
									.find(Boolean),
							}
						: {}),
					series: source.measures.map((m) => ({
						name: nameOf(m.name),
						values: r.rows.map((row) => row.measures[m.name] ?? 0),
					})),
				},
			};
		default:
			return {
				kind: "timeseries",
				options: {
					series: source.measures.map((m) => ({
						name: nameOf(m.name),
						points: r.rows.map((row) => [
							label(row.group),
							row.measures[m.name] ?? null,
						]),
					})),
				},
			};
	}
}

const REFERENCE = /\{([a-z0-9][a-z0-9_-]*)(?:#(\d+))?\.([a-z0-9_-]+)\}/g;

type Figure = { value: string | null; source?: string };

/**
 * Text with each reference placed as the kit's figure `{n}`, valued by the engine's resolved `refs`.
 * A narrative's refs come from its panel's read, a story caption's from its step's.
 */
export function figuresFor(
	text: string,
	refs: RefRead[],
	panels: EnginePanel[],
	read: BoardRead | undefined,
): { text: string; figures: Figure[] } {
	const figures: Figure[] = [];
	const placed = new Map<string, number>();
	const placedText = text.replace(
		REFERENCE,
		(_, panel: string, n: string | undefined, key: string) => {
			const written = `${panel}${n ? `#${n}` : ""}.${key}`;
			let at = placed.get(written);
			if (at === undefined) {
				const ref = refs.find((x) => x.ref === written);
				const from = panels.find((x) => x.id === panel);
				const read_ = read?.panels.find((x) => x.panel === panel);
				const bucket = from && aggregateOf(from)?.group_by?.bucket;
				figures.push(
					ref?.status === "ok"
						? {
								value:
									key === "group"
										? groupLabel(ref.value, bucket)
										: figure(ref.value),
								source: [
									from?.title || panel,
									n ? `row ${n}` : undefined,
									read_ ? `read ${clock(read_.read_at)}` : undefined,
								]
									.filter(Boolean)
									.join(" · "),
							}
						: { value: null },
				);
				at = figures.length;
				placed.set(written, at);
			}
			return `{${at}}`;
		},
	);
	return { text: placedText, figures };
}

function kitPanel(
	board: BoardOut,
	p: EnginePanel,
	ctx: KitContext,
	many: boolean,
	panels: EnginePanel[],
): PanelSpec<Kinds> {
	const r = ctx.read?.panels.find((x) => x.panel === p.id);
	const sourced = p.kind !== "narrative";
	const lit = ctx.story?.panel === p.id ? ctx.story.lit : [];
	const base = {
		id: p.id,
		...(ctx.story?.panel === p.id ? { focus: true } : {}),
		title: p.title || p.kind,
		mark: ctx.marks[p.id],
		actions: many
			? [{ id: ACTIONS.remove, icon: "remove", label: "Remove panel" }]
			: undefined,
		...(sourced
			? {
					footer: ctx.reading && r ? "Reading…" : r ? readLine(r) : "Reading…",
					footerWarning: warningOf(r, ctx),
					reading: !r,
					...(r?.run_id
						? {
								footerActions: [
									{ id: ACTIONS.readFrom, label: "Read from", icon: "info" },
								],
							}
						: {}),
				}
			: {}),
	};
	if (r && r.status !== "ok") {
		return {
			...base,
			kind: "cannot",
			options: {
				reason: r.issue?.message ?? "This source was not read.",
				remedy: remedyOf(r.status, r.issue?.code),
			},
		} as PanelSpec<Kinds>;
	}
	const source = aggregateOf(p);
	if (source && r && r.rows.length === 0) {
		return {
			...base,
			kind: "cannot",
			options: {
				reason: "No groups matched this plan in this World.",
				remedy: "Change the question, or read it in another World.",
			},
		} as PanelSpec<Kinds>;
	}
	if (source && r) {
		const { kind, options } = figureOptions(p, source, r, lit);
		const more = (r.groups ?? 0) > r.rows.length;
		return {
			...base,
			kind,
			...(more
				? { footer: `${base.footer} · top ${r.rows.length} of ${r.groups}` }
				: {}),
			options,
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
				options: { ...table(r), ...highlightRows(r, lit) },
			} as PanelSpec<Kinds>;
		case "record":
			return {
				...base,
				kind: "record",
				options: record(r),
			} as PanelSpec<Kinds>;
		case "map": {
			const left = r?.unplaced ?? 0;
			return {
				...base,
				kind: "map",
				flush: true,
				grow: 2,
				options: {
					dataRef: canvasRef(board.id, p.id),
					canvasId: canvasRef(board.id, p.id),
					geo: r?.geo ?? {},
					// The engine's setting: themed (follows the theme), none, or a style URL.
					...basemapOf(ctx.read?.map_basemap),
					styling: styling(r, ctx),
					...(left
						? {
								note: `${left.toLocaleString()} ${left === 1 ? "has" : "have"} no position`,
							}
						: {}),
				},
			} as PanelSpec<Kinds>;
		}
		case "narrative":
			return {
				...base,
				kind: "narrative",
				options: figuresFor(
					String(p.options?.text ?? ""),
					r?.refs ?? [],
					panels,
					ctx.read,
				),
			} as PanelSpec<Kinds>;
		default:
			return {
				...base,
				kind: "cannot",
				options: {
					reason: `Studio cannot draw a ${p.kind} panel yet.`,
					remedy: "Ask the assistant for another kind of panel.",
				},
			} as PanelSpec<Kinds>;
	}
}

/**
 * The World's definition with what the board's last read said of it: a neighbourhood past its cap
 * refuses every panel with `world.too_large`, and the definition warns of it in the engine's words.
 */
function withTooLarge(
	world: WorldDefinitionData,
	read: BoardRead | undefined,
): WorldDefinitionData {
	const issue = read?.panels.find(
		(p) => p.issue?.code === "world.too_large",
	)?.issue;
	if (!issue || world.warning) return world;
	return {
		...world,
		warning: { kind: "too-large", title: "Too large:", message: issue.message },
		action: world.action && { ...world.action, label: "Edit in Model" },
	};
}

/** The engine's board and its read as the kit's `BoardSpec`. */
export function toKitBoard(board: BoardOut, ctx: KitContext): KitBoard {
	const { read, now } = ctx;
	const all = board.spec.rows.flatMap((r) => r.panels);
	const many = all.length > 1;
	const stale = read ? now > Date.parse(read.stale_at) : false;
	const elsewhere = read && read.world.name !== board.world.name;
	return {
		title: board.title,
		header: {
			crumbs: [], // the tab names the board; the header does not repeat it
			chips: [
				// The World the board was read in, read-only: a click opens what it sees.
				ctx.world
					? { label: ctx.world.name, world: withTooLarge(ctx.world, read) }
					: {
							label: worldLabel(read?.world.name ?? board.world.name),
							variant: "outline",
						},
				...(elsewhere
					? [
							{
								label: `made in ${worldLabel(board.world.name)}`,
								tone: "muted" as const,
							},
						]
					: []),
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
				...(read?.story
					? [
							{
								id: ACTIONS.story,
								label: "Story",
								icon: "story",
								variant: "outline" as const,
							},
						]
					: []),
				{
					id: ACTIONS.menu,
					label: "Board menu",
					icon: "more",
					variant: "ghost",
					menu: true,
					options: [BOARD_MENU.rename, BOARD_MENU.fork, BOARD_MENU.delete],
					optionLabels: {
						[BOARD_MENU.fork]: "Fork",
						[BOARD_MENU.rename]: "Rename",
						[BOARD_MENU.delete]: "Delete…",
					},
				},
			],
		},
		rows: board.spec.rows.map(
			(row): RowSpec<Kinds> => ({
				// A canvas or map has no height of its own, so its row always fills: the
				// board's leftover height, or the row's own when the spec gave it one.
				...(row.fill ||
				row.panels.some((p) => p.kind === "canvas" || p.kind === "map")
					? { fill: true }
					: {}),
				...(row.height ? { height: row.height } : {}),
				panels: row.panels.map((p) => kitPanel(board, p, ctx, many, all)),
			}),
		),
	};
}

/** A canvas panel's graph, from its read: nodes typed `Model.type`, their properties as data. */
export function graphOf(r: PanelRead | undefined): GraphData | undefined {
	if (r?.status !== "ok") return undefined;
	return graphFrom(r.nodes, r.edges);
}

/** Each canvas's graph by its `canvasRef`, with the time of the read it is from. */
export type Drawn = Map<
	string,
	{ read_at: string; graph: GraphData | undefined }
>;

/**
 * The graphs of the open boards' reads. A panel not read since `before` keeps the same graph object:
 * a canvas given a new one draws it afresh, and drops what the viewer did there.
 */
export function drawnFrom(
	reads: { board: string; read: BoardRead | undefined }[],
	before: Drawn,
): Drawn {
	const out: Drawn = new Map();
	for (const { board, read } of reads)
		for (const p of read?.panels ?? []) {
			const ref = canvasRef(board, p.panel);
			const was = before.get(ref);
			out.set(
				ref,
				was?.read_at === p.read_at
					? was
					: { read_at: p.read_at, graph: graphOf(p) },
			);
		}
	return out;
}

/** The engine's nodes and edges as a canvas graph: nodes typed `Model.type`, edges `Model.edge`, properties as data. */
export function graphFrom(
	nodes: PanelRead["nodes"],
	edges: PanelRead["edges"],
): GraphData {
	return {
		nodes: nodes.map((n) => ({ id: n.id, type: n.type, data: n.properties })),
		edges: edges.map((e) => ({
			id: e.id,
			source: e.source,
			target: e.target,
			type: e.type,
		})),
	} as GraphData;
}
