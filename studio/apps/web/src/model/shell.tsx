/**
 * The Model product's two left columns, as props for the kit components that
 * draw them. Each hook is named for the component it feeds:
 *
 * | Hook | Feeds | Shows |
 * |---|---|---|
 * | `useModelNavVertical` | `NavVertical` (the shell's `leftNav`) | the views (Records and Loads among them), the graph picker, + New model |
 * | `useModelTreeView` | `TreeView` (the shell's `leftSection`) | every model › its node types, edge types and stitches |
 *
 * A route names them in its handle (`ShellHandle`) and the shell renders the
 * components. Every number shown is one the engine returns; a row whose
 * number the engine does not count yet shows none.
 */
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
	ArrowRight,
	Circle,
	Compass,
	Database,
	Hexagon,
	Layers,
	Network,
	Plus,
	Settings,
	Share2,
	ShieldCheck,
	Table2,
	Upload,
} from "lucide-react";
import type { MouseEvent } from "react";
import { useEffect, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router";
import { useSettingsRoute } from "@/settings/route";
import { drawnVersion, hueOf } from "./board";
import { NewModelDialog } from "./NewModelDialog";
import { modelPaths } from "./paths";
import {
	type ModelInfo,
	type StitchInfo,
	useGlobalModel,
	useGraph,
	useGraphs,
	useModels,
	useWorlds,
} from "./queries";
import { WorldDialog } from "./WorldDialog";

/** Which view a path is in, by the views column's keys. */
function viewOf(path: string, graph: string): string {
	const rest = path.slice(modelPaths.global(graph).length);
	if (rest === "" || rest === "/") return "global";
	return rest.split("/")[1] ?? "";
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

/** The Model views column: Global model, Models, Records, Loads, Stitches, Worlds, Guardrails, Database; the graph picker; + New model. */
export function useModelNavVertical(): NavVerticalProps {
	const { graph = "" } = useParams();
	const { pathname } = useLocation();
	const navigate = useNavigate();
	const { isAdmin, canModel } = useRole();
	const settings = useSettingsRoute();
	const info = useGraph(graph).data;
	const graphs = useGraphs().data ?? [];
	const models = useModels(graph).data ?? [];
	const worlds = useWorlds(graph).data ?? [];
	const [adding, setAdding] = useState(false);
	const [addingWorld, setAddingWorld] = useState(false);

	const go = (to: string) => () => navigate(to);
	const firstModel = models[0];
	const firstWorld = worlds[0];

	return {
		activeKey: viewOf(pathname, graph),
		header: {
			title: "Model",
			actions: canModel ? (
				<>
					<ButtonWithTooltip
						tooltip="New model"
						variant="ghost"
						size="icon-sm"
						aria-label="New model"
						onClick={() => setAdding(true)}
					>
						<Plus />
					</ButtonWithTooltip>
					<NewModelDialog
						graph={graph}
						open={adding}
						onOpenChange={setAdding}
					/>
					{addingWorld && (
						<WorldDialog
							graph={graph}
							open={addingWorld}
							onOpenChange={setAddingWorld}
						/>
					)}
				</>
			) : undefined,
			below: (
				<RichSelect
					label="Graph"
					triggerAriaLabel="Graph"
					triggerIcon={Hexagon}
					className="w-full"
					value={graph}
					options={graphs.map((g) => ({
						value: g.name,
						label: g.name,
						description: g.connection_kind,
					}))}
					onChange={(next) => navigate(modelPaths.global(next as string))}
					actions={[
						{ id: "all", label: "All graphs", onSelect: go(modelPaths.graphs) },
					]}
				/>
			),
		},
		groups: [
			{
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
						disabled: !firstModel,
						onClick: firstModel
							? go(modelPaths.model(graph, firstModel.name))
							: undefined,
					},
					{
						key: "records",
						name: "Records",
						icon: Table2,
						disabled: !firstModel,
						onClick: go(modelPaths.records(graph)),
					},
					{
						key: "loads",
						name: "Loads",
						icon: Upload,
						onClick: go(modelPaths.loads(graph)),
					},
					{
						key: "stitches",
						name: "Stitches",
						icon: Share2,
						onClick: go(modelPaths.stitches(graph)),
					},
					{
						key: "worlds",
						name: "Worlds",
						icon: Compass,
						disabled: !firstWorld && !isAdmin,
						onClick: firstWorld
							? go(modelPaths.world(graph, firstWorld.name))
							: () => setAddingWorld(true),
					},
					{
						key: "guardrails",
						name: "Guardrails",
						icon: ShieldCheck,
						onClick: go(modelPaths.guardrails(graph)),
					},
					{
						key: "database",
						name: "Database",
						icon: Database,
						count: info?.drift ? `${info.drift} drift` : undefined,
						countTone: "warning",
						onClick: go(modelPaths.database(graph)),
					},
				],
			},
		],
		bottomNavItems: [
			{
				key: "settings",
				name: "Settings",
				icon: Settings,
				onClick: () => settings.go("appearance"),
			},
		],
	};
}

/** A stitch's row label: `country ≡ NewsArticles.Country` or `City SERVED_BY → airport`. */
function stitchLabel(s: StitchInfo, from: string): string {
	const far =
		s.from_model === from
			? `${s.to_model}.${s.to_type}`
			: `${s.from_model}.${s.from_type}`;
	const near = s.from_model === from ? s.from_type : s.to_type;
	return s.kind === "anchor"
		? `${near}${s.from_property ? `.${s.from_property}` : ""} ≡ ${far}`
		: `${s.from_type} ${s.type ?? ""} → ${s.to_type}`.replace(/\s+/g, " ");
}

/** A tree row's icon, in its model's colour: a dot for a model, a circle for a node type, an arrow for an edge type. */
function rowIcon(kind: "model" | "node" | "edge" | "stitch", hue?: string) {
	if (kind === "model")
		return (
			<span
				aria-hidden
				className="size-2.5 shrink-0 rounded-full"
				style={{ background: hue }}
			/>
		);
	const Icon = { node: Circle, edge: ArrowRight, stitch: Share2 }[kind];
	return (
		<Icon
			aria-hidden
			className="size-3 shrink-0 text-muted-foreground"
			style={hue ? { color: hue } : undefined}
		/>
	);
}

/** The Model tree column: every model, the open one showing its node types, edge types and stitches. */
export function useModelTreeView(): TreeViewProps {
	const { graph = "", model: open = "", type = "" } = useParams();
	const navigate = useNavigate();
	const info = useGraph(graph).data;
	const global = useGlobalModel(graph).data;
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
					},
		);
	}, [open]);

	const link = (to: string) => ({
		href: to,
		onClick: (_id: string | number, _label: string, event: MouseEvent) => {
			event.preventDefault();
			navigate(to);
		},
	});
	const group = info ? `${graph} · ${info.connection_kind}` : graph;

	const items: TreeItem[] = (global?.models ?? []).map((m) => {
		const version = drawnVersion(m);
		const hue = `var(--color-data-${hueOf(m.name)})`;
		const node = rowIcon("node", hue);
		const edge = rowIcon("edge", hue);
		const stitches = (global?.stitches ?? []).filter(
			(s) => s.from_model === m.name || s.to_model === m.name,
		);
		return {
			id: `model:${m.name}`,
			label: m.name,
			icon: rowIcon("model", hue),
			group,
			title: m.description || undefined,
			...versionMeta(m),
			...link(modelPaths.model(graph, m.name)),
			children: [
				{
					id: `${m.name}:nodes`,
					label: "Node types",
					meta: m.node_types,
					children: (version?.node_types ?? []).map((t) => ({
						id: `${m.name}:${t.key}`,
						label: t.name,
						icon: node,
						...link(modelPaths.type(graph, m.name, t.key)),
					})),
				},
				{
					id: `${m.name}:edges`,
					label: "Edge types",
					meta: m.edge_types,
					children: (version?.edge_types ?? []).map((e) => ({
						id: `${m.name}:${e.key}`,
						label: `${e.name} · ${e.source} → ${e.target}`,
						icon: edge,
						...link(modelPaths.model(graph, m.name, "types")),
					})),
				},
				...(stitches.length
					? [
							{
								id: `${m.name}:stitches`,
								label: "Stitches",
								children: stitches.map((s) => ({
									id: `${m.name}:stitch:${s.id}`,
									label: stitchLabel(s, m.name),
									icon: rowIcon("stitch"),
									...link(modelPaths.stitches(graph)),
								})),
							},
						]
					: []),
			],
		};
	});

	return {
		variant: "column",
		items,
		searchable: true,
		searchPlaceholder: "Filter models and types",
		groupMeta: info ? { [group]: `${info.models} models` } : undefined,
		activeId: type ? `${open}:${type}` : open ? `model:${open}` : undefined,
		expanded,
		onExpandedChange: setExpanded,
	};
}
