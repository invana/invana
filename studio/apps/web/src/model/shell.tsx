/**
 * The Model product's two left columns, as props for the kit components that
 * draw them. Each hook is named for the component it feeds:
 *
 * | Hook | Feeds | Shows |
 * |---|---|---|
 * | `useModelNavVertical` | `NavVertical` (the shell's `leftNav`) | the views in four groups, Model · Data · Govern · Health, each with the engine's count (toned while a draft is open or a load runs); Agents and Access (Later) and Settings at its foot |
 * | `useModelTreeView` | `TreeView` (the shell's `leftSection`) | what the open view holds, under `ModelTreeHeader` |
 * | `ModelTreeHeader` | the tree's `header` | the Graph picker and the view's + (New model, New World, New guardrail, Upload a file) |
 *
 * | View | Tree |
 * |---|---|
 * | Global model | the models, then Stitches across models |
 * | One model | the same, the open model showing its node types, edge types, stitches, indexes and constraints |
 * | Worlds | Default, then the Worlds the reader may use |
 * | Guardrails | All guardrails, then each by its rule; one that matches nothing is flagged |
 * | Database | the drift findings by where they are |
 *
 * A route names them in its handle (`ShellHandle`) and the shell renders the
 * components. Every number shown is one the engine returns; a row whose
 * number the engine does not count yet shows none.
 */
import { dataVar } from "@invana/styling/color";
import {
	ButtonWithTooltip,
	type ExpandedKeys,
	type NavVerticalProps,
	RichSelect,
	type TreeItem,
	type TreeViewProps,
} from "@invana/ui";
import { useRole } from "@invana-studio/auth";
import {
	Activity,
	ArrowRight,
	Bot,
	Circle,
	Compass,
	Database,
	Gauge,
	Hexagon,
	KeyRound,
	Layers,
	ListTree,
	Lock,
	Network,
	Plus,
	Settings,
	Share2,
	ShieldCheck,
	Table2,
	TrendingUp,
	Upload,
} from "lucide-react";
import type { MouseEvent } from "react";
import { useEffect, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router";
import { useLoadCounts } from "@/graphdata/queries";
import { useSettingsRoute } from "@/settings/route";
import { drawnVersion, hueOf } from "./board";
import { KIND } from "./Drift";
import { GuardrailDialog } from "./GuardrailsPage";
import { NewModelDialog } from "./NewModelDialog";
import { modelPaths } from "./paths";
import {
	type Finding,
	type ModelInfo,
	type StitchInfo,
	useDrift,
	useGlobalModel,
	useGraph,
	useGraphs,
	useGuardrails,
	useWorlds,
} from "./queries";
import { WorldDialog } from "./WorldDialog";

/** A view of the Model product, by the views column's keys. */
type View =
	| "global"
	| "models"
	| "records"
	| "loads"
	| "worlds"
	| "guardrails"
	| "database";

/** Which view a path is in. */
function viewOf(path: string, graph: string): View {
	const rest = path.slice(modelPaths.global(graph).length);
	if (rest === "" || rest === "/") return "global";
	return (rest.split("/")[1] ?? "global") as View;
}

/** The version state on a model's row: "v1 · v2 draft", amber while a draft is open. */
function versionMeta(m: Pick<ModelInfo, "active" | "draft">) {
	const parts = [
		m.active ? `v${m.active}` : null,
		m.draft ? `v${m.draft} draft` : null,
	].filter(Boolean);
	return {
		meta: parts.join(" · ") || undefined,
		metaTone: m.draft ? ("warning" as const) : undefined,
	};
}

/** The Model views column: four groups of views, each counted by the engine. */
export function useModelNavVertical(): NavVerticalProps {
	const { graph = "" } = useParams();
	const { pathname } = useLocation();
	const navigate = useNavigate();
	const settings = useSettingsRoute();
	const info = useGraph(graph).data;
	const go = (to: string) => () => navigate(to);
	const later = { disabled: true, count: "Later" };
	const running = useLoadCounts(graph).data?.by_state.running ?? 0;

	return {
		activeKey: viewOf(pathname, graph),
		groups: [
			{
				label: "Model",
				items: [
					{
						key: "global",
						name: "Global model",
						icon: Network,
						onClick: go(modelPaths.global(graph)),
					},
					{
						key: "models",
						name: "Models",
						icon: Layers,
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
				],
			},
			{
				label: "Health",
				items: [
					{
						key: "database",
						name: "Database",
						icon: Database,
						count: info?.drift ? `${info.drift} drift` : undefined,
						countTone: "warning",
						onClick: go(modelPaths.database(graph)),
					},
					{ key: "usage", name: "Usage", icon: Activity, disabled: true },
					{
						key: "performance",
						name: "Performance",
						icon: Gauge,
						disabled: true,
					},
					{ key: "growth", name: "Growth", icon: TrendingUp, ...later },
				],
			},
		],
		bottomNavItems: [
			{ key: "agents", name: "Agents", icon: Bot, ...later },
			{ key: "access", name: "Access", icon: Lock, ...later },
			{
				key: "settings",
				name: "Settings",
				icon: Settings,
				onClick: () => settings.go("appearance"),
			},
		],
	};
}

/** The tree column's top: the Graph picker, and the open view's + when the reader may use it. */
export function ModelTreeHeader() {
	const { graph = "" } = useParams();
	const { pathname } = useLocation();
	const navigate = useNavigate();
	const { isAdmin, canModel } = useRole();
	const graphs = useGraphs().data ?? [];
	const view = viewOf(pathname, graph);
	const [open, setOpen] = useState(false);

	const plus: Partial<Record<View, { label: string; may: boolean }>> = {
		global: { label: "New model", may: canModel },
		models: { label: "New model", may: canModel },
		worlds: { label: "New World", may: isAdmin },
		guardrails: { label: "New guardrail", may: isAdmin },
		loads: { label: "Upload a file", may: canModel },
	};
	const action = plus[view];
	const onPlus = () =>
		view === "loads"
			? navigate(`${modelPaths.loads(graph)}?upload=1`)
			: setOpen(true);

	return (
		<div className="flex items-center gap-1.5 px-2 pt-2">
			<RichSelect
				label="Graph"
				triggerAriaLabel="Graph"
				triggerIcon={Hexagon}
				className="min-w-0 flex-1"
				value={graph}
				options={graphs.map((g) => ({
					value: g.name,
					label: g.name,
					description: g.connection_kind,
				}))}
				onChange={(next) => navigate(modelPaths.global(next as string))}
				actions={[
					{
						id: "all",
						label: "All graphs",
						onSelect: () => navigate(modelPaths.graphs),
					},
				]}
			/>
			{action?.may && (
				<ButtonWithTooltip
					tooltip={action.label}
					variant="ghost"
					size="icon-sm"
					aria-label={action.label}
					onClick={onPlus}
				>
					<Plus />
				</ButtonWithTooltip>
			)}
			{open && (view === "global" || view === "models") && (
				<NewModelDialog graph={graph} open={open} onOpenChange={setOpen} />
			)}
			{open && view === "worlds" && (
				<WorldDialog graph={graph} open={open} onOpenChange={setOpen} />
			)}
			{open && view === "guardrails" && (
				<GuardrailDialog graph={graph} onClose={() => setOpen(false)} />
			)}
		</div>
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
		const branch = (
			id: string,
			label: string,
			children: TreeItem[],
			meta?: TreeItem["meta"],
		): TreeItem[] =>
			children.length ? [{ id: `${m.name}:${id}`, label, meta, children }] : [];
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
					m.node_types,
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
					m.edge_types,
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

/** All guardrails, then each under its rule; one that matches nothing is flagged. */
function useGuardrailsTree(graph: string): TreeItem[] {
	const info = useGraph(graph).data;
	const rails = useGuardrails(graph).data ?? [];
	const link = useLink();
	const here = link(modelPaths.guardrails(graph));
	return [
		{
			id: "rails:all",
			label: "All guardrails",
			icon: rowIcon("rail"),
			meta: info?.guardrails,
			...here,
		},
		...rails.map((r) => ({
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
function useDatabaseTree(graph: string, open: boolean): TreeItem[] {
	const drift = useDrift(graph, open).data;
	const link = useLink();
	const here = link(modelPaths.database(graph));
	return (drift?.findings ?? []).map((f) => ({
		id: `${f.kind}:${f.where}`,
		label: f.where,
		group: WHERE[f.kind],
		meta: KIND[f.kind].text,
		metaTone: KIND[f.kind].tone,
		tone: KIND[f.kind].tone === "warning" ? ("warning" as const) : undefined,
		...here,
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
	const database = useDatabaseTree(graph, view === "database");
	const header = <ModelTreeHeader />;
	const column = { variant: "column" as const, searchable: true, header };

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
			activeId: "rails:all",
		};
	if (view === "database")
		return { ...column, items: database, searchPlaceholder: "Filter drift" };
	const group = info ? `${graph} · ${info.connection_kind}` : graph;
	return {
		...column,
		items: models,
		searchPlaceholder: "Filter models and types",
		groupMeta: info ? { [group]: `${info.models} models` } : undefined,
		activeId: type ? `${open}:${type}` : open ? `model:${open}` : undefined,
		expanded,
		onExpandedChange: setExpanded,
	};
}
