/**
 * The Model product's two left columns, as props for the kit components that
 * draw them. Each hook is named for the component it feeds:
 *
 * | Hook | Feeds | Shows |
 * |---|---|---|
 * | `useModelNavVertical` | `NavVertical` (the shell's `leftNav`) | the views in three groups, Model · Data · Health (Conformance opens from Overview), each with the engine's count (toned while a draft is open or a load runs); Access at its foot |
 * | `useModelTreeView` | `TreeView` (the shell's `leftSection`) | what the open view holds; each group's header counts the rows under it |
 * | `groupCounts` | a tree's `groupMeta` | the rows under each group, worded with `count` |
 *
 * | View | Tree |
 * |---|---|
 * | Global model | the models, then Stitches across models, then Not in a model (the labels the last drift check found in no model, counted); **+** New model and the Graph's **⋯** on the filter row |
 * | One model | the same, the open model showing its node types, edge types, stitches, indexes and constraints |
 *
 * A model is a `Layers` icon in its hue, its types in the same hue, each with its records as its meta (none
 * where the engine counts none); in an open draft a changed type wears a dot, its title saying what changed.
 * | Worlds | Default, then the Worlds the reader may use under Yours, each with its models or hops; + New World |
 * | History | the Action and Model filters, each row setting its URL parameter (a second click clears it) |
 * | Database | the drift findings by where they are |
 * | Conformance | each node type with the nodes breaking its rules, under Breaking nodes or In step |
 * | Overview · Usage · Performance | each model with its queries in 30 days, opening that view on it; the picked one active (Overview with none picked is the whole Graph) |
 *
 * A route names them in its handle (`ShellHandle`) and the shell renders the
 * components. Every number shown is one the engine returns; a row whose
 * number the engine does not count yet shows none.
 */
import { dataVar } from "@invana/styling/color";
import type {
	ExpandedKeys,
	NavVerticalProps,
	TreeItem,
	TreeViewProps,
} from "@invana/ui";
import {
	Activity,
	ArrowRight,
	Circle,
	Compass,
	Database,
	Gauge,
	Hash,
	History as HistoryIcon,
	KeyRound,
	Layers,
	LayoutGrid,
	Lock,
	Network,
	Share2,
	Table2,
	Upload,
} from "lucide-react";
import type { MouseEvent } from "react";
import { useEffect, useState } from "react";
import {
	useLocation,
	useNavigate,
	useParams,
	useSearchParams,
} from "react-router";
import { accessPaths } from "@/access/paths";
import { count } from "@/app/PageTitle";
import {
	useEdgeCounts,
	useLoadCounts,
	useRecordCounts,
} from "@/graphdata/queries";
import { drawnVersion } from "./board";
import { KIND, WHERE } from "./Drift";
import { GlobalModelActions, NewWorldAction } from "./GlobalModelActions";
import { CATEGORIES } from "./history";
import { useHues } from "./hues";
import { modelPaths } from "./paths";
import {
	type StitchInfo,
	useConformance,
	useDraftCheck,
	useDrift,
	useGlobalModel,
	useGraph,
	useGraphUsage,
	useHistory,
	useModels,
	useWorlds,
} from "./queries";
import { changesTo, stagedText } from "./staged";
import { TypeIconGlyph } from "./TypeIcon";
import { versionMeta } from "./versionMeta";

/** A view of the Model product, by the views column's keys. */
type View =
	| "global"
	| "models"
	| "records"
	| "loads"
	| "worlds"
	| "history"
	| "database"
	| "conformance"
	| "health"
	| "usage"
	| "performance";

/** Which view a path is in. */
function viewOf(path: string, graph: string): View {
	const rest = path.slice(modelPaths.global(graph).length);
	if (rest === "" || rest === "/") return "global";
	return (rest.split("/")[1] ?? "global") as View;
}

/** The Model views column: three groups of views, each counted by the engine. */
export function useModelNavVertical(): NavVerticalProps {
	const { graph = "" } = useParams();
	const { pathname } = useLocation();
	const navigate = useNavigate();
	const info = useGraph(graph).data;
	const go = (to: string) => () => navigate(to);
	const running = useLoadCounts(graph).data?.by_state.running ?? 0;
	const usage = useGraphUsage(graph, HEALTH_DAYS).data;
	const view = viewOf(pathname, graph);

	return {
		// A model's own pages are the Global model view's.
		activeKey: view === "models" ? "global" : view,
		groups: [
			{
				label: "Model",
				items: [
					{
						key: "global",
						name: "Global model",
						icon: Network,
						count: info?.models,
						countTone: info?.drafts ? "warning" : undefined,
						onClick: go(modelPaths.global(graph)),
					},
					{
						key: "history",
						name: "History",
						icon: HistoryIcon,
						onClick: go(modelPaths.history(graph)),
					},
				],
			},
			{
				label: "Data",
				items: [
					{
						key: "records",
						name: "Records",
						icon: Table2,
						count: info ? `${info.node_types} types` : undefined,
						disabled: info?.node_types === 0,
						onClick: go(modelPaths.records(graph)),
					},
					{
						key: "loads",
						name: "Loads",
						icon: Upload,
						count: info?.loads,
						countTone: running ? "info" : undefined,
						dotTone: running ? "info" : undefined,
						onClick: go(modelPaths.loads(graph)),
					},
					{
						key: "worlds",
						name: "Worlds",
						icon: Compass,
						count: info?.worlds,
						onClick: go(modelPaths.world(graph, "default")),
					},
				],
			},
			{
				label: "Health",
				items: [
					{
						key: "health",
						name: "Overview",
						icon: LayoutGrid,
						onClick: go(modelPaths.health(graph)),
					},
					{
						key: "database",
						name: "Database",
						icon: Database,
						count: info?.drift ? `${info.drift} drift` : undefined,
						countTone: "warning",
						onClick: go(modelPaths.database(graph)),
					},
					{
						key: "usage",
						name: "Usage",
						icon: Activity,
						count: usage ? usage.runs.toLocaleString() : undefined,
						onClick: go(modelPaths.usage(graph)),
					},
					{
						key: "performance",
						name: "Performance",
						icon: Gauge,
						count: usage?.slow
							? `${usage.slow.toLocaleString()} slow`
							: undefined,
						countTone: "warning",
						onClick: go(modelPaths.performance(graph)),
					},
				],
			},
		],
		bottomNavItems: [
			{
				key: "access",
				name: "Access",
				icon: Lock,
				count: info?.policies,
				onClick: go(accessPaths.home()),
			},
		],
	};
}

/** A tree's `groupMeta`: each group's header counts the rows under it, in `noun`. */
export function groupCounts(
	items: TreeItem[],
	noun: string,
	plural?: string,
): Record<string, string> {
	const counts: Record<string, number> = {};
	for (const item of items)
		if (item.group) counts[item.group] = (counts[item.group] ?? 0) + 1;
	return Object.fromEntries(
		Object.entries(counts).map(([group, n]) => [group, count(n, noun, plural)]),
	);
}

/** A stitch's row label: `country ≡ NewsArticles.Country` or `City SERVED_BY → airport`. */
function stitchLabel(s: StitchInfo, from?: string): string {
	if (!from)
		return s.kind === "anchor"
			? `${s.from_model}.${s.from_property} ≡ ${s.to_model}.${s.to_property}`
			: `${s.from_type} ${s.name ?? s.type ?? ""} → ${s.to_type}`;
	const far =
		s.from_model === from
			? `${s.to_model}.${s.to_type}`
			: `${s.from_model}.${s.from_type}`;
	const near = s.from_model === from ? s.from_type : s.to_type;
	return s.kind === "anchor"
		? `${near}${s.from_property ? `.${s.from_property}` : ""} ≡ ${far}`
		: `${s.from_type} ${s.type ?? ""} → ${s.to_type}`.replace(/\s+/g, " ");
}

/** A tree row's icon, in its model's colour when it has one. */
/** A tree row's glyph by what the row is, in its model's hue when given. */
export function rowIcon(
	kind:
		| "model"
		| "node"
		| "edge"
		| "stitch"
		| "index"
		| "constraint"
		| "world"
		| "label",
	hue?: string,
) {
	if (kind === "model")
		return (
			<Layers
				aria-hidden
				className="size-3.5 shrink-0"
				style={{ color: hue }}
			/>
		);
	const Icon = {
		node: Circle,
		edge: ArrowRight,
		stitch: Share2,
		index: Hash,
		constraint: KeyRound,
		world: Compass,
		label: Database,
	}[kind];
	return (
		<Icon
			aria-hidden
			className={`size-3 shrink-0 ${kind === "edge" && !hue ? "text-primary" : "text-muted-foreground"}`}
			style={hue ? { color: hue } : undefined}
		/>
	);
}

function useLink() {
	const navigate = useNavigate();
	return (to: string) => ({
		href: to,
		onClick: (_id: string | number, _label: string, event: MouseEvent) => {
			event.preventDefault();
			navigate(to);
		},
	});
}

/**
 * A stitch's row meta: how often it was crossed (the engine's count; 0 reads "no data" in amber), its kind
 * until the engine has counted, or "end gone" with an error dot when one end is no longer in the model.
 */
const stitchMeta = (s: StitchInfo) => {
	if (s.state === "removed" || s.gone)
		return {
			meta: "end gone",
			metaTone: "destructive" as const,
			tone: "error" as const,
		};
	if (s.crossings === null) return { meta: s.kind };
	return s.crossings === 0
		? { meta: "no data", metaTone: "warning" as const }
		: { meta: s.crossings.toLocaleString() };
};

/** The models, the open one showing its node types, edge types, stitches, indexes and constraints. */
function useModelsTree(graph: string, open: string): TreeItem[] {
	const info = useGraph(graph).data;
	const global = useGlobalModel(graph).data;
	const link = useLink();
	const group = info ? `${graph} · ${info.connection_kind}` : graph;
	const nodeCounts = useRecordCounts(graph).data;
	const edgeCounts = useEdgeCounts(graph, "default").data;
	const opened = global?.models.find((m) => m.name === open);
	const staged = useDraftCheck(graph, open, Boolean(opened?.draft)).data
		?.staged;
	/** A type's records as its meta, and in the open draft a dot saying what changed. */
	const typeMeta = (model: string, type: string, n: number | undefined) => {
		const changed =
			model === open && opened?.draft
				? stagedText(changesTo(staged, type))
				: null;
		return {
			meta: n === undefined ? undefined : n.toLocaleString(),
			...(changed && {
				tone: "warning" as const,
				title: `${changed} in the draft`,
			}),
		};
	};

	/** Whether the open draft stages a change on `where` (`type.property`). */
	const isStaged = (model: string, where: string) =>
		model === open &&
		Boolean(opened?.draft) &&
		Boolean(staged?.some((c) => c.where === where));

	const models: TreeItem[] = (global?.models ?? []).map((m) => {
		const version = drawnVersion(m);
		const stitches = (global?.stitches ?? []).filter(
			(s) => s.from_model === m.name || s.to_model === m.name,
		);
		const props = (version?.node_types ?? []).flatMap((t) =>
			t.properties.map((p) => ({ type: t, p })),
		);
		const indexes = props.filter(({ p }) => p.index !== "none");
		const constraints = props.filter(
			({ p }) => p.key || p.unique || p.required || p.constraint,
		);
		// A branch counts the rows under it, so it agrees with them while a draft is open;
		// with rows staged it reads "1 · 3 staged" in amber.
		const branch = (
			id: string,
			label: string,
			children: TreeItem[],
		): TreeItem[] => {
			if (!children.length) return [];
			const pending = children.filter((c) => c.metaTone === "warning").length;
			return [
				{
					id: `${m.name}:${id}`,
					label,
					meta:
						pending && id !== "nodes" && id !== "edges"
							? `${children.length - pending} · ${pending} staged`
							: children.length,
					...(pending && id !== "nodes" && id !== "edges"
						? { metaTone: "warning" as const }
						: {}),
					children,
				},
			];
		};
		return {
			id: `model:${m.name}`,
			label: m.name,
			icon: rowIcon("model"),
			strong: true,
			group,
			title: m.description || undefined,
			isExpanded: m.name === open,
			...versionMeta(m),
			...link(modelPaths.model(graph, m.name)),
			children: [
				...branch(
					"nodes",
					"Node types",
					(version?.node_types ?? []).map((t) => ({
						id: `${m.name}:${t.key}`,
						label: t.name,
						// The type's own icon in its model's colour (the hexagon when none is set).
						icon: (
							<span
								aria-hidden
								className="flex shrink-0"
								style={{ color: dataVar(m.hue) }}
							>
								<TypeIconGlyph icon={t.icon} className="size-3.5" />
							</span>
						),
						...typeMeta(
							m.name,
							t.name,
							nodeCounts?.find((c) => c.model === m.name && c.type === t.name)
								?.count,
						),
						...link(modelPaths.type(graph, m.name, t.key)),
					})),
				),
				...branch(
					"edges",
					"Edge types",
					(version?.edge_types ?? []).map((e) => ({
						id: `${m.name}:${e.key}`,
						label: `${e.name} · ${e.source} → ${e.target}`,
						icon: rowIcon("edge"),
						...typeMeta(
							m.name,
							e.name,
							edgeCounts?.find((c) => c.model === m.name && c.type === e.name)
								?.count,
						),
						...link(modelPaths.model(graph, m.name, "types")),
					})),
				),
				...branch(
					"stitches",
					"Stitches",
					stitches.map((s) => ({
						id: `${m.name}:stitch:${s.id}`,
						label: stitchLabel(s, m.name),
						icon: rowIcon("stitch"),
						...stitchMeta(s),
						...link(modelPaths.stitch(graph, s.id)),
					})),
				),
				...branch(
					"indexes",
					"Indexes",
					indexes.map(({ type, p }) => ({
						id: `${m.name}:index:${type.key}:${p.name}`,
						label: `${type.name}.${p.name}`,
						icon: rowIcon("index"),
						...(isStaged(m.name, `${type.name}.${p.name}`)
							? { meta: `${p.index} · staged`, metaTone: "warning" as const }
							: { meta: p.index }),
						...link(modelPaths.type(graph, m.name, type.key)),
					})),
				),
				...branch(
					"constraints",
					"Constraints",
					constraints.map(({ type, p }) => ({
						id: `${m.name}:constraint:${type.key}:${p.name}`,
						label: `${type.name}.${p.name}`,
						icon: rowIcon("constraint"),
						meta: [
							p.key && "key",
							p.unique && "unique",
							p.required && "required",
							isStaged(m.name, `${type.name}.${p.name}`) && "staged",
						]
							.filter(Boolean)
							.join(" · "),
						...(isStaged(m.name, `${type.name}.${p.name}`)
							? { metaTone: "warning" as const }
							: {}),
						...link(modelPaths.type(graph, m.name, type.key)),
					})),
				),
			],
		};
	});
	if (open) return models;
	const stitches = global?.stitches ?? [];
	// The labels no model declares, as the last drift check stored them; each opens Database, where drift lists them.
	const undeclared: TreeItem[] = (global?.undeclared ?? []).map((u) => ({
		id: `label:${u.label}`,
		label: u.label,
		icon: rowIcon("label"),
		group: "Not in a model",
		meta: u.count.toLocaleString(),
		...link(modelPaths.database(graph)),
	}));
	return [
		...models,
		...(stitches.length
			? [
					{
						id: "stitches",
						label: "Stitches",
						icon: rowIcon("stitch"),
						group: "Across models",
						meta: stitches.length,
						children: stitches.map((s) => ({
							id: `stitch:${s.id}`,
							label: stitchLabel(s),
							icon: rowIcon("stitch"),
							...stitchMeta(s),
							...link(modelPaths.stitch(graph, s.id)),
						})),
					},
				]
			: []),
		...undeclared,
	];
}

/** Default, then the Worlds the reader may use. */
function useWorldsTree(graph: string): TreeItem[] {
	const worlds = useWorlds(graph).data;
	const link = useLink();
	return [
		{
			id: "world:default",
			label: "Default",
			icon: rowIcon("world"),
			meta: "every model",
			...link(modelPaths.world(graph, "default")),
		},
		...(worlds?.worlds ?? []).map((w) => ({
			id: `world:${w.name}`,
			label: w.name,
			icon: rowIcon("world"),
			group: "Yours",
			meta: w.neighbourhood
				? count(w.neighbourhood.hops, "hop")
				: count(w.models.length, "model"),
			title: w.description || undefined,
			...link(modelPaths.world(graph, w.name)),
		})),
	];
}

/** History's filters: the Action categories and the models, each row toggling its parameter in the URL. */
function useHistoryTree(graph: string): TreeItem[] {
	const models = useModels(graph).data ?? [];
	const [search] = useSearchParams();
	const navigate = useNavigate();
	const toggle = (key: "action" | "model", value: string) => {
		const next = new URLSearchParams(search);
		if (next.get(key) === value) next.delete(key);
		else next.set(key, value);
		const query = next.toString();
		return {
			href: `${modelPaths.history(graph)}${query ? `?${query}` : ""}`,
			onClick: (_id: string | number, _label: string, event: MouseEvent) => {
				event.preventDefault();
				navigate(`${modelPaths.history(graph)}${query ? `?${query}` : ""}`);
			},
		};
	};
	const link = useLink();
	const all = useHistory(graph, {}, 0, undefined, 1).data?.total;
	return [
		{
			id: "all",
			label: "All changes",
			icon: <HistoryIcon aria-hidden className="size-3.5 shrink-0" />,
			meta: all?.toLocaleString(),
			...link(modelPaths.history(graph)),
		},
		...CATEGORIES.map((c) => ({
			id: `action:${c.id}`,
			label: c.label,
			group: "Action",
			...toggle("action", c.id),
		})),
		...models.map((m) => ({
			id: `model:${m.name}`,
			label: m.name,
			group: "Model",
			icon: rowIcon("model", dataVar(m.hue)),
			...toggle("model", m.name),
		})),
	];
}

/** Each node type with the nodes breaking its rules, the broken first; a row narrows the page to it. */
function useConformanceTree(graph: string, open: boolean): TreeItem[] {
	const checked = useConformance(graph, open).data;
	const hue = useHues(graph);
	const link = useLink();
	const types = checked?.by_type ?? [];
	// A name two models share reads with its model, so the rows tell apart.
	const shared = (name: string) =>
		types.filter((t) => t.type === name).length > 1;
	return types.map((t) => ({
		id: `type:${t.model}.${t.type}`,
		label: shared(t.type) ? `${t.model}.${t.type}` : t.type,
		icon: rowIcon("node", dataVar(hue(t.model))),
		group: t.breaking ? "Breaking nodes" : "In step",
		meta: t.breaking.toLocaleString(),
		metaTone: t.breaking ? ("warning" as const) : undefined,
		title: `${t.model}.${t.type}`,
		...link(modelPaths.conformance(graph, `${t.model}.${t.type}`)),
	}));
}

/** The drift findings, by where they are; drift is read only while the Database view is open. */
function useDatabaseTree(graph: string, open: boolean): TreeItem[] {
	const drift = useDrift(graph, open).data;
	const link = useLink();
	const here = link(modelPaths.database(graph));
	const findings = drift?.findings ?? [];
	// A finding two models share reads with its model, so the rows tell apart.
	const shared = (kind: string, where: string) =>
		findings.filter((f) => f.kind === kind && f.where === where).length > 1;
	return findings.map((f) => ({
		id: `${f.kind}:${f.model ?? ""}:${f.where}`,
		label:
			f.model && shared(f.kind, f.where) ? `${f.model}.${f.where}` : f.where,
		group: WHERE[f.kind],
		meta: KIND[f.kind].text,
		metaTone: KIND[f.kind].tone,
		tone: KIND[f.kind].tone === "warning" ? ("warning" as const) : undefined,
		...here,
	}));
}

/** The window the Health tree counts queries over, in days. */
const HEALTH_DAYS = 30;

/** Each model with its queries in 30 days, most used first and "none" in amber, opening Usage or Performance on it; counted only while Health is open. */
function useHealthTree(
	graph: string,
	view: "health" | "usage" | "performance",
	open: boolean,
): TreeItem[] {
	const models = useModels(graph).data ?? [];
	const runs = useGraphUsage(graph, HEALTH_DAYS, open).data;
	const link = useLink();
	const counted = new Map(runs?.models.map((m) => [m.model, m.runs]));
	const used = (name: string) => counted.get(name) ?? 0;
	return [...models]
		.sort((a, b) => (runs ? used(b.name) - used(a.name) : 0))
		.map((m) => ({
			id: `model:${m.name}`,
			label: m.name,
			icon: rowIcon("model"),
			strong: true,
			group: `Queries in ${HEALTH_DAYS} days`,
			...(runs
				? used(m.name)
					? { meta: used(m.name).toLocaleString() }
					: { meta: "none", metaTone: "warning" as const }
				: {}),
			...link(modelPaths[view](graph, m.name)),
		}));
}

/** The Model tree column for the open view. */
export function useModelTreeView(): TreeViewProps {
	const { graph = "", model: open = "", type = "", world = "" } = useParams();
	const { pathname } = useLocation();
	const info = useGraph(graph).data;
	const view = viewOf(pathname, graph);
	// The Stitches across models start open, as the board draws them.
	const [expanded, setExpanded] = useState<ExpandedKeys>({ stitches: true });

	// The open model shows its branches, whichever way the reader came to it.
	useEffect(() => {
		if (!open) return;
		setExpanded((now) =>
			now === true
				? now
				: {
						...now,
						[`model:${open}`]: true,
						[`${open}:nodes`]: true,
						[`${open}:edges`]: true,
						[`${open}:stitches`]: true,
						[`${open}:indexes`]: true,
						[`${open}:constraints`]: true,
					},
		);
	}, [open]);

	const models = useModelsTree(graph, open);
	const worlds = useWorldsTree(graph);
	const history = useHistoryTree(graph);
	const database = useDatabaseTree(graph, view === "database");
	const conforming = useConformanceTree(graph, view === "conformance");
	const healthView =
		view === "health" || view === "performance" ? view : "usage";
	const health = useHealthTree(
		graph,
		healthView,
		view === "health" || view === "usage" || view === "performance",
	);
	const runs = useGraphUsage(
		graph,
		HEALTH_DAYS,
		view === "health" || view === "usage" || view === "performance",
	).data?.runs;
	// The header of the models' queries carries the Graph's total, the engine's.
	const queriesMeta =
		runs === undefined
			? undefined
			: { [`Queries in ${HEALTH_DAYS} days`]: runs.toLocaleString() };
	const [search] = useSearchParams();
	const column = { variant: "column" as const, searchable: true };

	if (view === "worlds")
		return {
			...column,
			items: worlds,
			searchActions: <NewWorldAction graph={graph} />,
			searchPlaceholder: "Filter worlds",
			groupMeta: {
				Yours: worlds.filter((w) => w.group === "Yours").length,
			},
			activeId: `world:${world}`,
		};
	if (view === "history")
		return {
			...column,
			items: history,
			searchPlaceholder: "Filter changes",
			groupMeta: groupCounts(history, "filter"),
			// The tree lights each filter picked, the action and the model; with none, All changes.
			activeId:
				search.get("action") || search.get("model")
					? [
							search.get("action") ? `action:${search.get("action")}` : null,
							search.get("model") ? `model:${search.get("model")}` : null,
						].filter((id): id is string => id !== null)
					: "all",
		};
	if (view === "database")
		return {
			...column,
			items: database,
			searchPlaceholder: "Filter drift",
			groupMeta: groupCounts(database, "finding"),
		};
	if (view === "conformance")
		return {
			...column,
			items: conforming,
			searchPlaceholder: "Filter types",
			groupMeta: groupCounts(conforming, "type"),
			activeId: search.get("type") ? `type:${search.get("type")}` : undefined,
		};
	if (view === "health")
		return {
			...column,
			items: health,
			groupMeta: queriesMeta,
			searchPlaceholder: "Filter models",
			activeId: search.get("model")
				? `model:${search.get("model")}`
				: undefined,
		};
	if (view === "usage" || view === "performance")
		return {
			...column,
			items: health,
			groupMeta: queriesMeta,
			searchPlaceholder: "Filter models",
			activeId: `model:${search.get("model") ?? health[0]?.label ?? ""}`,
		};
	const group = info ? `${graph} · ${info.connection_kind}` : graph;
	const actions =
		view === "global"
			? { searchActions: <GlobalModelActions graph={graph} /> }
			: {};
	return {
		...column,
		...actions,
		items: models,
		searchPlaceholder: "Filter models and types",
		// The models' header counts them; the stitches count sits on their own row.
		groupMeta: {
			...(models.some((m) => m.group === group)
				? {
						[group]: count(
							models.filter((m) => m.group === group).length,
							"model",
						),
					}
				: {}),
		},
		activeId: type ? `${open}:${type}` : open ? `model:${open}` : undefined,
		expanded,
		onExpandedChange: setExpanded,
	};
}
