/**
 * The Model product's two left columns, as props for the kit components that
 * draw them. Each hook is named for the component it feeds:
 *
 * | Hook | Feeds | Shows |
 * |---|---|---|
 * | `useModelNavVertical` | `NavVertical` (the shell's `leftNav`) | the views in four groups, Model · Data · Govern · Health, each with the engine's count (toned while a draft is open or a load runs); Agents and Access (Later) at its foot |
 * | `useModelTreeView` | `TreeView` (the shell's `leftSection`) | what the open view holds; each group's header counts the rows under it |
 * | `groupCounts` | a tree's `groupMeta` | the rows under each group, worded with `count` |
 *
 * | View | Tree |
 * |---|---|
 * | Global model | the models, then Stitches across models; **+** New model and the Graph's **⋯** on the filter row |
 * | One model | the same, the open model showing its node types, edge types, stitches, indexes and constraints |
 * | Worlds | Default, then the Worlds the reader may use |
 * | Guardrails | each guardrail by its rule; one that matches nothing is flagged |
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
	Bot,
	Circle,
	Compass,
	Database,
	Gauge,
	History as HistoryIcon,
	KeyRound,
	LayoutGrid,
	ListChecks,
	ListTree,
	Lock,
	Network,
	Share2,
	ShieldCheck,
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
import { count } from "@/app/PageTitle";
import { useLoadCounts } from "@/graphdata/queries";
import { drawnVersion, hueOf } from "./board";
import { KIND } from "./Drift";
import { GlobalModelActions } from "./GlobalModelActions";
import { CATEGORIES } from "./history";
import { modelPaths } from "./paths";
import {
	type Finding,
	type ModelInfo,
	type StitchInfo,
	useConformance,
	useDrift,
	useGlobalModel,
	useGraph,
	useGraphUsage,
	useGuardrails,
	useModels,
	useWorlds,
} from "./queries";

/** A view of the Model product, by the views column's keys. */
type View =
	| "global"
	| "models"
	| "records"
	| "loads"
	| "worlds"
	| "guardrails"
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

/** The active version on a model's row, or "not published"; an open draft is said by the model's own page and the status bar. */
function versionMeta(m: Pick<ModelInfo, "active">) {
	return { meta: m.active ? `v${m.active}` : "not published" };
}

/** The Model views column: four groups of views, each counted by the engine. */
export function useModelNavVertical(): NavVerticalProps {
	const { graph = "" } = useParams();
	const { pathname } = useLocation();
	const navigate = useNavigate();
	const info = useGraph(graph).data;
	const go = (to: string) => () => navigate(to);
	const later = { disabled: true, count: "Later" };
	const running = useLoadCounts(graph).data?.by_state.running ?? 0;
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
						onClick: go(modelPaths.loads(graph)),
					},
				],
			},
			{
				label: "Govern",
				items: [
					{
						key: "worlds",
						name: "Worlds",
						icon: Compass,
						count: info?.worlds,
						onClick: go(modelPaths.world(graph, "default")),
					},
					{
						key: "guardrails",
						name: "Guardrails",
						icon: ShieldCheck,
						count: info?.guardrails,
						onClick: go(modelPaths.guardrails(graph)),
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
						key: "conformance",
						name: "Conformance",
						icon: ListChecks,
						count: info?.breaking ? `${info.breaking} breaking` : undefined,
						countTone: "warning",
						onClick: go(modelPaths.conformance(graph)),
					},
					{
						key: "usage",
						name: "Usage",
						icon: Activity,
						onClick: go(modelPaths.usage(graph)),
					},
					{
						key: "performance",
						name: "Performance",
						icon: Gauge,
						onClick: go(modelPaths.performance(graph)),
					},
				],
			},
		],
		bottomNavItems: [
			{ key: "agents", name: "Agents", icon: Bot, ...later },
			{ key: "access", name: "Access", icon: Lock, ...later },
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
function rowIcon(
	kind:
		| "model"
		| "node"
		| "edge"
		| "stitch"
		| "index"
		| "constraint"
		| "world"
		| "rail",
	hue?: string,
) {
	if (kind === "model")
		return (
			<span
				aria-hidden
				className="size-2.5 shrink-0 rounded-full"
				style={{ background: hue }}
			/>
		);
	const Icon = {
		node: Circle,
		edge: ArrowRight,
		stitch: Share2,
		index: ListTree,
		constraint: KeyRound,
		world: Compass,
		rail: ShieldCheck,
	}[kind];
	return (
		<Icon
			aria-hidden
			className="size-3 shrink-0 text-muted-foreground"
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

/** A stitch's row meta: its kind, or that it was removed. */
const stitchMeta = (s: StitchInfo) =>
	s.state === "removed"
		? { meta: "removed", metaTone: "destructive" as const }
		: { meta: s.kind };

/** The models, the open one showing its node types, edge types, stitches, indexes and constraints. */
function useModelsTree(graph: string, open: string): TreeItem[] {
	const info = useGraph(graph).data;
	const global = useGlobalModel(graph).data;
	const link = useLink();
	const group = info ? `${graph} · ${info.connection_kind}` : graph;

	const models: TreeItem[] = (global?.models ?? []).map((m) => {
		const version = drawnVersion(m);
		const hue = dataVar(hueOf(m.name));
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
		// A branch counts the rows under it, so it agrees with them while a draft is open.
		const branch = (
			id: string,
			label: string,
			children: TreeItem[],
		): TreeItem[] =>
			children.length
				? [{ id: `${m.name}:${id}`, label, meta: children.length, children }]
				: [];
		return {
			id: `model:${m.name}`,
			label: m.name,
			icon: rowIcon("model", hue),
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
						icon: rowIcon("node", hue),
						...link(modelPaths.type(graph, m.name, t.key)),
					})),
				),
				...branch(
					"edges",
					"Edge types",
					(version?.edge_types ?? []).map((e) => ({
						id: `${m.name}:${e.key}`,
						label: `${e.name} · ${e.source} → ${e.target}`,
						icon: rowIcon("edge", hue),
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
						meta: p.index,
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
						]
							.filter(Boolean)
							.join(" · "),
						...link(modelPaths.type(graph, m.name, type.key)),
					})),
				),
			],
		};
	});
	if (open) return models;
	const stitches = global?.stitches ?? [];
	return stitches.length
		? [
				...models,
				{
					id: "stitches",
					label: "Stitches",
					icon: rowIcon("stitch"),
					group: "Across models",
					children: stitches.map((s) => ({
						id: `stitch:${s.id}`,
						label: stitchLabel(s),
						icon: rowIcon("stitch"),
						...stitchMeta(s),
						...link(modelPaths.stitch(graph, s.id)),
					})),
				},
			]
		: models;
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
			title: w.description || undefined,
			...link(modelPaths.world(graph, w.name)),
		})),
	];
}

/** Each guardrail under its rule; one that matches nothing is flagged. */
function useGuardrailsTree(graph: string): TreeItem[] {
	const rails = useGuardrails(graph).data ?? [];
	const link = useLink();
	const here = link(modelPaths.guardrails(graph));
	return rails.map((r) => ({
		id: `rail:${r.id}`,
		label: r.target,
		icon: rowIcon("rail"),
		group: r.rule === "never_leaves" ? "Never leaves" : "Masked",
		title: r.name,
		...(r.matches === 0
			? {
					meta: "matches nothing",
					metaTone: "warning" as const,
					tone: "warning" as const,
				}
			: {
					meta: `${r.matches} ${r.matches === 1 ? "property" : "properties"}`,
				}),
		...here,
	}));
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
	return [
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
			icon: rowIcon("model", dataVar(hueOf(m.name))),
			...toggle("model", m.name),
		})),
	];
}

const WHERE: Record<Finding["kind"], string> = {
	"label.undeclared": "In the database only",
	"type.undeclared": "In the database only",
	"key.undeclared": "In the database only",
	"label.missing": "In the model only",
	"type.missing": "In the model only",
	"key.unseen": "In the model only",
	"index.missing": "Indexes and constraints",
	"index.undeclared": "Indexes and constraints",
	"range.unfit": "Ranges",
};

/** The drift findings, by where they are; drift is read only while the Database view is open. */
/** Each node type with the nodes breaking its rules, the broken first; a row narrows the page to it. */
function useConformanceTree(graph: string, open: boolean): TreeItem[] {
	const checked = useConformance(graph, open).data;
	const link = useLink();
	const types = checked?.by_type ?? [];
	// A name two models share reads with its model, so the rows tell apart.
	const shared = (name: string) =>
		types.filter((t) => t.type === name).length > 1;
	return types.map((t) => ({
		id: `type:${t.model}.${t.type}`,
		label: shared(t.type) ? `${t.model}.${t.type}` : t.type,
		icon: rowIcon("node", dataVar(hueOf(t.model))),
		group: t.breaking ? "Breaking nodes" : "In step",
		meta: t.breaking.toLocaleString(),
		metaTone: t.breaking ? ("warning" as const) : undefined,
		title: `${t.model}.${t.type}`,
		...link(modelPaths.conformance(graph, `${t.model}.${t.type}`)),
	}));
}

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

/** Each model with its queries in 30 days (SHf), opening Usage or Performance on it; counted only while Health is open. */
function useHealthTree(
	graph: string,
	view: "health" | "usage" | "performance",
	open: boolean,
): TreeItem[] {
	const models = useModels(graph).data ?? [];
	const runs = useGraphUsage(graph, 30, open).data;
	const link = useLink();
	const counted = new Map(runs?.models.map((m) => [m.model, m.runs]));
	return models.map((m) => ({
		id: `model:${m.name}`,
		label: m.name,
		icon: rowIcon("model", dataVar(hueOf(m.name))),
		meta: counted.has(m.name)
			? `${(counted.get(m.name) ?? 0).toLocaleString()} queries`
			: undefined,
		title: runs ? `Queries in the last ${runs.days} days` : undefined,
		...link(modelPaths[view](graph, m.name)),
	}));
}

/** The Model tree column for the open view. */
export function useModelTreeView(): TreeViewProps {
	const { graph = "", model: open = "", type = "", world = "" } = useParams();
	const { pathname } = useLocation();
	const info = useGraph(graph).data;
	const view = viewOf(pathname, graph);
	const [expanded, setExpanded] = useState<ExpandedKeys>({});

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
	const rails = useGuardrailsTree(graph);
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
	const [search] = useSearchParams();
	const column = { variant: "column" as const, searchable: true };

	if (view === "worlds")
		return {
			...column,
			items: worlds,
			searchPlaceholder: "Filter worlds",
			activeId: `world:${world}`,
		};
	if (view === "guardrails")
		return {
			...column,
			items: rails,
			searchPlaceholder: "Filter guardrails",
			groupMeta: groupCounts(rails, "guardrail"),
		};
	if (view === "history")
		return {
			...column,
			items: history,
			searchPlaceholder: "Filter by action or model",
			groupMeta: groupCounts(history, "filter"),
			// The tree lights each filter picked: the action and the model.
			activeId: [
				search.get("action") ? `action:${search.get("action")}` : null,
				search.get("model") ? `model:${search.get("model")}` : null,
			].filter((id): id is string => id !== null),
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
			searchPlaceholder: "Filter models",
			activeId: search.get("model")
				? `model:${search.get("model")}`
				: undefined,
		};
	if (view === "usage" || view === "performance")
		return {
			...column,
			items: health,
			searchPlaceholder: "Filter models",
			activeId: `model:${search.get("model") ?? health[0]?.label ?? ""}`,
		};
	const group = info ? `${graph} · ${info.connection_kind}` : graph;
	const actions =
		view === "global"
			? { searchActions: <GlobalModelActions graph={graph} /> }
			: {};
	const across = models.find((m) => m.id === "stitches");
	return {
		...column,
		...actions,
		items: models,
		searchPlaceholder: "Filter models and types",
		// Each header counts the rows under it: the models, and the stitches across them.
		groupMeta: {
			...(models.some((m) => m.group === group)
				? {
						[group]: count(
							models.filter((m) => m.group === group).length,
							"model",
						),
					}
				: {}),
			...(across?.children
				? {
						"Across models": count(
							across.children.length,
							"stitch",
							"stitches",
						),
					}
				: {}),
		},
		activeId: type ? `${open}:${type}` : open ? `model:${open}` : undefined,
		expanded,
		onExpandedChange: setExpanded,
	};
}
