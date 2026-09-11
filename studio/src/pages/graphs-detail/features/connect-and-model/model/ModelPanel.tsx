/**
 * The Model panel — authoring, in the one rail (`Model · Observations v2 draft`).
 *
 * The Modeller used to be a page of its own. It is a panel now
 * (docs/for-developers/modules/explore/spec.md), and this is the surface the hi-fi draws:
 *
 * ```
 * Model / Observations / v2 draft        v2 · draft   v1 · active   Publish v2
 * Node types (4)                                                          + add
 *   Pattern     staged   7 props · key · if · then …
 *   Observation          8 props · kind · direction …
 * Edge types (8)                                                          + add
 * ─────────────────────────────────────────────────────────────────────────────
 * 6 staged                                                        ⌘↵ commit
 * ```
 *
 * Two rules from [model-editor.md] are visible in every list here:
 *
 * - **Staged rows sort first** (ME5), each carrying a `staged` chip, so what is
 *   about to land reads before what already has.
 * - **The draft is the staged set** (ME2, ME4). Nothing is posted as you edit;
 *   the bar reads the difference between the draft and the version it replaces,
 *   which is why it survives a reload and reads the same to everyone.
 *
 * The commit is one action for the whole set (ME5) — never a per-row save.
 */

import { useGraphConnectionQuery } from "@/hooks/queries/useGraphs";
import {
	useCommitDraftMutation,
	useCreateDraftMutation,
	useDiscardStagedChangeMutation,
	useDiscardStagedSetMutation,
	useModelVersionQuery,
	useModelVersionsQuery,
	useModelsQuery,
	useStagedSetQuery,
	useVersionDiffQuery,
} from "@/hooks/queries/useModels";
import { CompatibilityBanner } from "@/pages/graphs-detail/features/connect-and-model/CompatibilityBanner";
import { DeleteModelDialog } from "@/pages/graphs-detail/features/connect-and-model/model/components/DeleteModelDialog";
import { EdgeTypeFormDialog } from "@/pages/graphs-detail/features/connect-and-model/model/components/EdgeTypeFormDialog";
import { ImportModelDialog } from "@/pages/graphs-detail/features/connect-and-model/model/components/ImportModelDialog";
import { ModelFormDialog } from "@/pages/graphs-detail/features/connect-and-model/model/components/ModelFormDialog";
import { NodeTypeFormDialog } from "@/pages/graphs-detail/features/connect-and-model/model/components/NodeTypeFormDialog";
import { PropertyEditor } from "@/pages/graphs-detail/features/connect-and-model/model/components/PropertyEditor";
import { PropertyKeyFormDialog } from "@/pages/graphs-detail/features/connect-and-model/model/components/PropertyKeyFormDialog";
import { PropertyMappingTable } from "@/pages/graphs-detail/features/connect-and-model/model/components/PropertyMappingTable";
import type {
	ModelEditCtx,
	ModelSelection,
} from "@/pages/graphs-detail/features/connect-and-model/model/types";
import { useLinksSection } from "@/pages/graphs-detail/features/connect-and-model/stitch/useLinksSection";
import { ListPanelChrome } from "@/pages/graphs-detail/shared/ListPanel";
import { SectionTitle } from "@/pages/graphs-detail/shared/SectionTitle";
import { WorkRow } from "@/pages/graphs-detail/shared/WorkRow";
import { modelsApi } from "@/services/api/models";
import type {
	GraphModelSummary,
	StagedChange,
	StagedSet,
} from "@/types/models";
import type { GraphVersionResponse } from "@/types/schemas";
import { PanelStatusBar, StatusCount, StatusCrumb } from "@/ui/PanelStatusBar";
import {
	Breadcrumb,
	BreadcrumbItem,
	BreadcrumbLink,
	BreadcrumbList,
	BreadcrumbPage,
	BreadcrumbSeparator,
	Button,
	CardFooter,
	PanelStack,
	type PanelStackSection,
	Spinner,
	cn,
} from "@invana/ui";
import {
	Boxes,
	Check,
	Download,
	Lock,
	Maximize2,
	Pencil,
	Plus,
	RotateCcw,
	Sparkles,
	Trash2,
	Upload,
	X,
} from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";

interface Props {
	username: string;
	graphSlug: string;
	onClose?: () => void;
	/** The model whose draft (or active version) the canvas is drawing. */
	selectedModelId: string | null;
	onSelectModel: (id: string | null) => void;
	/** The type the canvas has selected — its form spans the main column (ME6). */
	selection: ModelSelection | null;
	onSelect: (selection: ModelSelection | null) => void;
	/** Opens the model canvas in the main area. */
	onOpenCanvas: (modelId: string) => void;
	/** Opens the derived union as its own page — it belongs to no one model. */
	onOpenGlobalModel?: () => void;
	/** Read what the database actually holds — the mirror, never the model. */
	onIntrospect?: () => void;
	isIntrospecting?: boolean;
}

export function ModelPanel({
	username,
	graphSlug,
	onClose,
	selectedModelId,
	onSelectModel,
	selection,
	onSelect,
	onOpenCanvas,
	onOpenGlobalModel,
	onIntrospect,
	isIntrospecting,
}: Props) {
	const [importing, setImporting] = useState(false);
	// Authoring the model itself — its name, description and validation mode.
	// `null` in the dialog means create; a model means edit (DM1: a model is
	// named for its domain, and the name is the first thing anyone changes).
	const [editingModel, setEditingModel] = useState<
		GraphModelSummary | null | "new"
	>(null);
	const [deletingModel, setDeletingModel] = useState<GraphModelSummary | null>(
		null,
	);
	const models = useModelsQuery(username, graphSlug);
	const items = (models.data ?? []).filter((m) => m.origin !== "introspected");
	const selected = items.find((m) => m.id === selectedModelId) ?? null;

	return (
		<>
			<ListPanelChrome
				// The header names what is open, and `Models` is the way back out of
				// it (ME17). It can be a link because `PanelContent`'s title is a
				// `<span>` — a tab label could not have carried one (ME18).
				title={
					selected ? (
						<Breadcrumb>
							<BreadcrumbList className="gap-1 text-xs sm:gap-1">
								<BreadcrumbItem>
									<BreadcrumbLink asChild>
										<button
											type="button"
											onClick={() => {
												onSelectModel(null);
												onSelect(null);
											}}
										>
											Models
										</button>
									</BreadcrumbLink>
								</BreadcrumbItem>
								<BreadcrumbSeparator />
								<BreadcrumbItem className="min-w-0">
									<BreadcrumbPage className="truncate">
										{selected.name}
									</BreadcrumbPage>
								</BreadcrumbItem>
							</BreadcrumbList>
						</Breadcrumb>
					) : (
						"Model"
					)
				}
				icon={Boxes}
				onRefresh={() => models.refetch()}
				isRefreshing={models.isFetching}
				searchable={selected === null}
				searchLabel="Search models"
				listControls={selected === null}
				onClose={onClose}
				leadingActions={
					selected === null
						? [
								{
									key: "new",
									name: "New model — named for its domain",
									icon: Plus,
									onClick: () => setEditingModel("new"),
								},
								{
									key: "import",
									name: "Import a model or start from a starter",
									icon: Upload,
									onClick: () => setImporting(true),
								},
							]
						: [
								{
									key: "edit",
									name: "Edit this model's name and description",
									icon: Pencil,
									onClick: () => setEditingModel(selected),
								},
								{
									key: "delete",
									name: "Delete this model and every version of it",
									icon: Trash2,
									onClick: () => setDeletingModel(selected),
								},
							]
				}
			>
				{({ search }) => {
					if (selected) {
						return (
							<ModelDetail
								key={selected.id}
								username={username}
								graphSlug={graphSlug}
								model={selected}
								selection={selection}
								onSelect={onSelect}
								onOpenCanvas={() => onOpenCanvas(selected.id)}
								onOpenGlobalModel={onOpenGlobalModel}
								onEditModel={() => setEditingModel(selected)}
								onDeleteModel={() => setDeletingModel(selected)}
								onIntrospect={onIntrospect}
								isIntrospecting={isIntrospecting}
							/>
						);
					}

					const rows = items.filter((m) =>
						m.name.toLowerCase().includes(search.toLowerCase()),
					);
					return (
						<div className="flex h-full min-h-0 flex-col">
							<div className="flex-1 overflow-y-auto">
								{models.isLoading ? (
									<div className="p-4">
										<Spinner />
									</div>
								) : rows.length === 0 ? (
									<p className="p-4 text-sm text-muted-foreground">
										No models yet. A model is authored against a domain — not
										against this Graph — so it travels. Start a new one, import
										an artefact, or begin from a starter.
									</p>
								) : (
									rows.map((model) => (
										<ModelListRow
											key={model.id}
											model={model}
											active={model.id === selectedModelId}
											onClick={() => {
												onSelectModel(model.id);
												onOpenCanvas(model.id);
											}}
										/>
									))
								)}
							</div>
							<PanelStatusBar
								left={<StatusCrumb active>Models ({items.length})</StatusCrumb>}
								right="a model belongs to its domain, not to this Graph"
							/>
						</div>
					);
				}}
			</ListPanelChrome>
			<ModelFormDialog
				open={editingModel !== null}
				username={username}
				graphSlug={graphSlug}
				model={editingModel === "new" ? null : editingModel}
				onClose={() => setEditingModel(null)}
			/>
			<DeleteModelDialog
				model={deletingModel}
				username={username}
				graphSlug={graphSlug}
				onClose={() => setDeletingModel(null)}
				onDeleted={() => {
					// The open model is gone — go back to the list rather than leaving
					// a detail view of something that no longer exists.
					onSelectModel(null);
					onSelect(null);
				}}
			/>
			<ImportModelDialog
				open={importing}
				username={username}
				graphSlug={graphSlug}
				onClose={() => setImporting(false)}
				onImported={(modelId) => {
					setImporting(false);
					onSelectModel(modelId);
					onOpenCanvas(modelId);
				}}
			/>
		</>
	);
}

function ModelListRow({
	model,
	active: selected,
	onClick,
}: {
	model: GraphModelSummary;
	/** The model the panel is open on — it stays marked while the drawer is open. */
	active: boolean;
	onClick: () => void;
}) {
	const active = model.active_version?.version;
	return (
		<WorkRow
			active={selected}
			onClick={onClick}
			tone={active ? "info" : "muted"}
			title={model.name}
			subtitle={
				<span className="truncate">
					{active ? `v${active} active` : "never published"}
					{model.description ? ` · ${model.description}` : ""}
				</span>
			}
		/>
	);
}

// ─────────────────────────────────────────────────────────────────────────────
// One model: the version bar, its types, and the staged set
// ─────────────────────────────────────────────────────────────────────────────

function ModelDetail({
	username,
	graphSlug,
	model,
	selection,
	onSelect,
	onOpenCanvas,
	onOpenGlobalModel,
	onEditModel,
	onDeleteModel,
	onIntrospect,
	isIntrospecting,
}: {
	username: string;
	graphSlug: string;
	model: GraphModelSummary;
	selection: ModelSelection | null;
	onSelect: (selection: ModelSelection | null) => void;
	onOpenCanvas: () => void;
	onOpenGlobalModel?: () => void;
	onEditModel: () => void;
	onDeleteModel: () => void;
	onIntrospect?: () => void;
	isIntrospecting?: boolean;
}) {
	const { data: connection } = useGraphConnectionQuery(username, graphSlug);
	const versions = useModelVersionsQuery(username, graphSlug, model.id);
	const list = versions.data ?? [];
	const draft = list.find((v) => v.status === "draft") ?? null;
	const active = list.find((v) => v.status === "active") ?? null;

	// The draft is what is edited; with none, the active version is read-only
	// until someone opens the next draft (ME3).
	const openVersionId = draft?.id ?? active?.id ?? null;
	const version = useModelVersionQuery(
		username,
		graphSlug,
		model.id,
		openVersionId ?? undefined,
	);

	const staged = useStagedSetQuery(username, graphSlug, model.id, !!draft);
	const createDraft = useCreateDraftMutation(username, graphSlug);
	const commit = useCommitDraftMutation(username, graphSlug);
	const discardAll = useDiscardStagedSetMutation(username, graphSlug);
	const discardOne = useDiscardStagedChangeMutation(username, graphSlug);

	// Authoring happens on a draft (ME3) — but *needing* one must not mean
	// *finding* one. Every add below is always offered; the first one opens the
	// draft on the way (ME11), so nobody has to know that "New draft" is the
	// secret first step before the editor appears at all.
	const [freshDraftId, setFreshDraftId] = useState<string | null>(null);
	const ctx: ModelEditCtx | undefined = draft
		? { username, graphSlug, modelId: model.id, versionId: draft.id }
		: freshDraftId
			? { username, graphSlug, modelId: model.id, versionId: freshDraftId }
			: undefined;
	const [adding, setAdding] = useState<"node" | "edge" | "key" | null>(null);

	/** Open the authoring form, drafting first when this model has no draft. */
	const authoring = async (what: "node" | "edge" | "key") => {
		if (!ctx) {
			const version = await createDraft.mutateAsync({
				modelId: model.id,
				basedOn: active?.version ?? null,
			});
			setFreshDraftId(version.id);
		}
		setAdding(what);
	};

	const stagedSet: StagedSet | null = draft ? (staged.data ?? null) : null;
	const stagedNames = new Set(
		(stagedSet?.changes ?? [])
			.filter((c) => c.op !== "removed")
			.map((c) => `${c.kind}:${c.name}`),
	);

	// ⌘↵ commits, exactly as the staged bar says it does.
	useEffect(() => {
		if (!stagedSet?.can_commit) return;
		const onKey = (e: KeyboardEvent) => {
			if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
				e.preventDefault();
				commit.mutate({ modelId: model.id });
			}
		};
		window.addEventListener("keydown", onKey);
		return () => window.removeEventListener("keydown", onKey);
	}, [stagedSet?.can_commit, commit, model.id]);

	const tree = version.data;
	const nodeTypes = sortStagedFirst(
		tree?.node_types ?? [],
		stagedNames,
		"node_type",
	);
	const edgeTypes = sortStagedFirst(
		tree?.edge_types ?? [],
		stagedNames,
		"edge_type",
	);

	// Stitch hands the model a drawer and a dialog; the model places both
	// (stitch-models.md ST12). One direction — `model → stitch`, never back.
	const { section: linksSection, dialog: linksDialog } = useLinksSection({
		username,
		graphSlug,
		versionId: active?.id ?? null,
		selection,
		onOpenGlobalModel,
	});

	// Six drawers, always all six (ME14). A section that vanished when its subject
	// emptied would re-lay-out the stack under the reader and throw away the sizes
	// they dragged; an empty body says so instead.
	const sections: PanelStackSection[] = [
		{
			id: "node-types",
			title: <SectionTitle count={nodeTypes.length}>Node types</SectionTitle>,
			headerActions: [
				{
					key: "add",
					name: ctx
						? "Add a node type — or draw one on the canvas"
						: "Add a node type — this opens a draft first",
					icon: Plus,
					onClick: () => void authoring("node"),
				},
			],
			content: (
				<div className="pb-2.5">
					{nodeTypes.length === 0 ? (
						<p className="px-3 text-sm text-muted-foreground">
							Nothing modelled yet.
						</p>
					) : (
						nodeTypes.map((nt) => (
							<TypeRow
								key={nt.id}
								name={nt.name}
								staged={stagedNames.has(`node_type:${nt.name}`)}
								detail={propertySummary(nt.property_mappings?.length ?? 0, nt)}
								active={
									selection?.kind === "node_type" && selection.name === nt.name
								}
								onClick={() => onSelect({ kind: "node_type", name: nt.name })}
							/>
						))
					)}
				</div>
			),
		},
		{
			id: "edge-types",
			title: <SectionTitle count={edgeTypes.length}>Edge types</SectionTitle>,
			headerActions: [
				{
					key: "add",
					name: ctx
						? "Declare an edge type — or drag one type onto another"
						: "Declare an edge type — this opens a draft first",
					icon: Plus,
					onClick: () => void authoring("edge"),
				},
			],
			content: (
				<div className="pb-2.5">
					{edgeTypes.length === 0 ? (
						<p className="px-3 text-sm text-muted-foreground">
							No edge types. Drag one type onto another on the canvas to declare
							one — the endpoints come from the drag.
						</p>
					) : (
						edgeTypes.map((et) => (
							<TypeRow
								key={et.id}
								name={et.name}
								staged={stagedNames.has(`edge_type:${et.name}`)}
								detail={`${(et.source_node_types ?? []).join(" · ") || "—"} → ${
									(et.target_node_types ?? []).join(" · ") || "—"
								}`}
								active={
									selection?.kind === "edge_type" && selection.name === et.name
								}
								onClick={() => onSelect({ kind: "edge_type", name: et.name })}
							/>
						))
					)}
				</div>
			),
		},
		/* Type detail: properties, keys and constraints — inspect by default, edit
		   while drafting (domain-models.md · Surfaces). It is a drawer of its own
		   rather than replacing the lists, so the shape of the model stays on
		   screen while one type is worked on. Selecting on the canvas fills this
		   body and leaves the drawer exactly as the reader left it (ME16). */
		{
			id: "selected-type",
			title: <SectionTitle>Selected type</SectionTitle>,
			defaultCollapsed: true,
			headerActions: selection
				? [
						{
							key: "open",
							name: "Open it on the canvas — the full form spans the column there",
							icon: Maximize2,
							onClick: onOpenCanvas,
						},
					]
				: undefined,
			content:
				selection && tree ? (
					<TypeDetail
						tree={tree}
						selection={selection}
						ctx={ctx}
						onAddKey={() => void authoring("key")}
						onOpenDraft={() =>
							createDraft.mutate(
								{ modelId: model.id, basedOn: active?.version ?? null },
								{ onSuccess: (v) => setFreshDraftId(v.id) },
							)
						}
					/>
				) : (
					<p className="px-3 pb-2.5 text-sm text-muted-foreground">
						Select a type — on the canvas, or in the lists above — and its
						properties, keys and constraints read here.
					</p>
				),
		},
		/* Stitching lives here, on the model it is about (stitch-models.md ST12).
		   A link joins two models, so neither owns it — but *declaring* one always
		   starts from a type you already have selected. The union the links imply
		   is a page, not a row in this list: it belongs to no model. */
		linksSection,
		{
			id: "keys",
			title: (
				<SectionTitle count={tree?.property_keys.length ?? 0}>
					Keys
				</SectionTitle>
			),
			defaultCollapsed: true,
			headerActions: [
				{
					key: "add",
					name: "A property key is global to the version; types map to it",
					icon: Plus,
					onClick: () => void authoring("key"),
				},
			],
			content: (
				<div className="px-3 pb-2.5">
					{(tree?.property_keys ?? []).length === 0 ? (
						<p className="text-sm text-muted-foreground">
							No property keys yet. A key is defined once per version and mapped
							onto the types that carry it.
						</p>
					) : (
						<p className="text-sm text-muted-foreground">
							{(tree?.property_keys ?? []).map((k) => k.name).join(" · ")}
						</p>
					)}
				</div>
			),
		},
		{
			id: "staged",
			title: <SectionTitle count={stagedSet?.count ?? 0}>Staged</SectionTitle>,
			defaultCollapsed: true,
			content: (
				<div className="pb-2.5">
					{stagedSet && stagedSet.count > 0 ? (
						stagedSet.changes.map((change) => (
							<StagedRow
								key={change.id}
								change={change}
								onDiscard={() =>
									discardOne.mutate({ modelId: model.id, changeId: change.id })
								}
							/>
						))
					) : (
						<p className="px-3 text-sm text-muted-foreground">
							{draft
								? "Nothing staged. Every add, edit and delete lands here first, and one commit publishes the set (ME2)."
								: "No draft open, so nothing can be staged."}
						</p>
					)}
				</div>
			),
		},
	];

	return (
		<div className="flex h-full min-h-0 flex-col">
			{/* Where you are is the panel header's crumb (ME17); what is left on
			    this row is the version readout, which belongs to the model rather
			    than to any one of its drawers. */}
			<div className="flex shrink-0 items-center gap-2 border-b px-3 py-1.5">
				<span className="ml-auto">
					<VersionBar
						draft={draft?.version ?? null}
						active={active?.version ?? null}
						username={username}
						graphSlug={graphSlug}
						modelId={model.id}
						activeVersionId={active?.id ?? null}
					/>
				</span>
			</div>

			{/* Renders nothing when the bound database's version is inside the
			    connector's tested window. When it is not, writes are blocked
			    server-side, and this is where a person finds that out — at the
			    surface that would otherwise refuse their save (ME10). Above the
			    stack, not in it: a blocked write is not a section of the model. */}
			{connection ? (
				<div className="shrink-0 px-3 pt-2.5">
					<CompatibilityBanner
						username={username}
						graphSlug={graphSlug}
						connection={connection}
					/>
				</div>
			) : null}

			{/* The single most confusing state this panel can be in: a published
			    version, where the editor exists but nothing is editable. Saying so
			    — with the one action that changes it — beats leaving a person to
			    infer it from buttons that are not there (ME11). */}
			{!ctx ? (
				<div className="flex shrink-0 items-start gap-2 border-b px-3 py-2.5 text-xs">
					<Lock className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground" />
					<div className="min-w-0 flex-1">
						<p className="text-foreground">
							{active
								? `v${active.version} is published — published versions never change.`
								: "Nothing published yet."}
						</p>
						<p className="text-muted-foreground">
							Editing happens on a draft, and committing it publishes the next
							version.
						</p>
					</div>
					<Button
						size="sm"
						variant="outline"
						className="h-6 shrink-0 px-2 text-xs"
						disabled={createDraft.isPending}
						onClick={() =>
							createDraft.mutate(
								{ modelId: model.id, basedOn: active?.version ?? null },
								{ onSuccess: (v) => setFreshDraftId(v.id) },
							)
						}
					>
						{createDraft.isPending ? "Opening…" : "Open a draft"}
					</Button>
				</div>
			) : null}

			{/* The stack fills what is left. Node types and Edge types arrive open
			    and share it; the other four are closed headers beneath them (ME15). */}
			<div className="min-h-0 flex-1">
				<PanelStack sections={sections} withHandle />
			</div>

			<CardFooter className="shrink-0 flex-wrap gap-2 border-t">
				{draft ? (
					<>
						<Button
							size="sm"
							disabled={!stagedSet?.can_commit || commit.isPending}
							// The action says why rather than going quiet (ME5).
							title={stagedSet?.reason ?? "Commit the staged set"}
							onClick={() => commit.mutate({ modelId: model.id })}
						>
							<Check /> Publish {draft.version ? `v${draft.version}` : "draft"}
						</Button>
						<Button
							size="sm"
							variant="outline"
							disabled={!stagedSet?.count || discardAll.isPending}
							title={
								stagedSet?.count
									? "Put the draft back to the published version"
									: "Nothing staged to discard"
							}
							onClick={() => discardAll.mutate(model.id)}
						>
							<RotateCcw /> Discard
						</Button>
					</>
				) : (
					<Button
						size="sm"
						title="Open the next draft — a published version never changes"
						onClick={() =>
							createDraft.mutate({
								modelId: model.id,
								basedOn: active?.version ?? null,
							})
						}
					>
						<Plus /> New draft
					</Button>
				)}
				<Button
					size="sm"
					variant="outline"
					title="Rename it, or change its description and validation mode"
					onClick={onEditModel}
				>
					<Pencil /> Edit
				</Button>
				<Button
					size="sm"
					variant="outline"
					disabled={!active}
					title={
						active
							? "One file — package id and content hash travel with it"
							: "Nothing published to export yet"
					}
					onClick={() => downloadArtefact(username, graphSlug, model)}
				>
					<Download /> Export
				</Button>
				<span className="flex-1" />
				<Button
					size="sm"
					variant="ghost"
					title="Delete this model and every version of it"
					onClick={onDeleteModel}
				>
					<Trash2 /> Delete
				</Button>
				{onIntrospect ? (
					<Button
						size="sm"
						variant="ghost"
						disabled={isIntrospecting}
						title="Read what the database actually holds — the mirror, never the model"
						onClick={onIntrospect}
					>
						<Sparkles /> {isIntrospecting ? "Reading…" : "Introspect"}
					</Button>
				) : null}
			</CardFooter>

			{ctx ? (
				<>
					<NodeTypeFormDialog
						open={adding === "node"}
						ctx={ctx}
						nodeType={null}
						existingNodeTypes={tree?.node_types ?? []}
						onClose={() => setAdding(null)}
					/>
					<EdgeTypeFormDialog
						open={adding === "edge"}
						ctx={ctx}
						edgeType={null}
						existingNodeTypes={tree?.node_types ?? []}
						onClose={() => setAdding(null)}
					/>
					<PropertyKeyFormDialog
						open={adding === "key"}
						ctx={ctx}
						propertyKey={null}
						onClose={() => setAdding(null)}
					/>
				</>
			) : null}

			{linksDialog}

			<PanelStatusBar
				left={<StatusCrumb active>{model.name}</StatusCrumb>}
				middle={[
					draft ? (
						<StatusCount
							key="staged"
							tone={stagedSet?.count ? "info" : "muted"}
						>
							{stagedSet?.count ?? 0} staged
						</StatusCount>
					) : (
						<StatusCount key="read-only">read-only — no draft open</StatusCount>
					),
				]}
				right={stagedSet?.can_commit ? "⌘↵ commit" : undefined}
			/>
		</div>
	);
}

// ─────────────────────────────────────────────────────────────────────────────
// Pieces
// ─────────────────────────────────────────────────────────────────────────────

/**
 * `v2 · draft` beside `v1 · active`, **and what changed between them**.
 *
 * A list of version numbers with no account of what moved is a list nobody can
 * act on (domain-models.md · Surfaces). The draft's account is its staged set,
 * already on the bar below; the published version's is its diff against the one
 * before it, which the title carries so it costs no room.
 */
function VersionBar({
	draft,
	active,
	username,
	graphSlug,
	modelId,
	activeVersionId,
}: {
	draft: string | null;
	active: string | null;
	username: string;
	graphSlug: string;
	modelId: string;
	activeVersionId: string | null;
}) {
	const diff = useVersionDiffQuery(
		username,
		graphSlug,
		modelId,
		activeVersionId ?? undefined,
	);
	const changed = diff.data
		? [
				countLabel(
					"node type",
					diff.data.added_node_types,
					diff.data.removed_node_types,
					diff.data.modified_node_types,
				),
				countLabel(
					"edge type",
					diff.data.added_edge_types,
					diff.data.removed_edge_types,
					diff.data.modified_edge_types,
				),
			]
				.filter(Boolean)
				.join(" · ")
		: "";

	return (
		<span className="flex items-center gap-1.5 text-meta font-semibold leading-none">
			{draft ? (
				<span className="border border-primary/25 bg-primary/15 px-2 py-0.5 text-primary">
					v{draft ?? "—"} · draft
				</span>
			) : null}
			{active ? (
				<span
					className="border border-border px-2 py-0.5 text-muted-foreground"
					title={
						changed
							? `v${active} changed ${changed} against the version before it`
							: `v${active} is the first published version`
					}
				>
					v{active} · active
				</span>
			) : (
				<span className="border border-border px-2 py-0.5 text-muted-foreground">
					never published
				</span>
			)}
		</span>
	);
}

/** `2 node types added, 1 removed` — or nothing, when nothing moved. */
function countLabel(
	noun: string,
	added: string[],
	removed: string[],
	modified: { name: string }[],
): string {
	const parts = [
		added.length ? `+${added.length}` : "",
		removed.length ? `-${removed.length}` : "",
		modified.length ? `~${modified.length}` : "",
	].filter(Boolean);
	return parts.length ? `${parts.join(" ")} ${noun}s` : "";
}

function TypeRow({
	name,
	staged,
	detail,
	active,
	onClick,
}: {
	name: string;
	staged: boolean;
	detail: string;
	active: boolean;
	onClick: () => void;
}) {
	return (
		<WorkRow
			active={active}
			onClick={onClick}
			tone={staged ? "info" : "muted"}
			title={
				<span className="flex items-center gap-1.5">
					{name}
					{staged ? <StagedChip /> : null}
				</span>
			}
			subtitle={<span className="truncate">{detail}</span>}
		/>
	);
}

/**
 * The selected type's properties, keys and constraints — **in the panel**.
 *
 * The canvas selects; the panel edits (explore/spec.md E3, model-editor.md C7).
 * So a property is added here, never in a modal over the drawing, and the
 * fuller form — name, parent, abstract, delete — spans the main column beneath
 * the canvas where there is room for it (ME6).
 *
 * Read-only without a draft: a published version is pan-and-zoom only (ME3), and
 * the block says which version it is showing rather than looking editable and
 * refusing on save.
 */
function TypeDetail({
	tree,
	selection,
	ctx,
	onAddKey,
	onOpenDraft,
}: {
	tree: GraphVersionResponse;
	selection: ModelSelection;
	ctx: ModelEditCtx | undefined;
	onAddKey: () => void;
	/** The way out of a read-only version, offered where the editing would be. */
	onOpenDraft: () => void;
}) {
	const node =
		selection.kind === "node_type"
			? (tree.node_types.find((t) => t.name === selection.name) ?? null)
			: null;
	const edge =
		selection.kind === "edge_type"
			? (tree.edge_types.find((t) => t.name === selection.name) ?? null)
			: null;
	const type = node ?? edge;
	if (!type) return null;

	const constraints = tree.constraints.filter(
		(c) => c.target_label === type.name,
	);

	return (
		// The drawer header says *Selected type*; which one it is belongs here, so
		// the header keeps one label and one position however the selection moves
		// (ME16). `open` is the drawer's own header action.
		<div className="px-3 pb-2.5">
			<p className="mb-1.5 flex items-baseline gap-2">
				<span className="truncate font-medium text-foreground">
					{type.name}
				</span>
				<span className="shrink-0 text-meta text-muted-foreground">
					{node ? "node type" : "edge type"}
				</span>
			</p>

			{edge ? (
				<p className="mb-1.5 truncate text-sm text-muted-foreground">
					{(edge.source_node_types ?? []).join(" · ") || "—"} →{" "}
					{(edge.target_node_types ?? []).join(" · ") || "—"}
				</p>
			) : null}

			{ctx ? (
				<PropertyEditor
					ctx={ctx}
					kind={node ? "node" : "edge"}
					typeId={type.id}
					mappings={type.property_mappings}
					propertyKeys={tree.property_keys}
				/>
			) : (
				<>
					<PropertyMappingTable mappings={type.property_mappings} />
					<button
						type="button"
						onClick={onOpenDraft}
						className="mt-1.5 text-xs text-primary hover:underline"
					>
						Open a draft to add, remove or retype these
					</button>
				</>
			)}

			{constraints.length ? (
				<p className="mt-2 text-xs text-muted-foreground">
					constraints ·{" "}
					{constraints
						.map((c) => `${c.constraint_type} (${c.properties.join(", ")})`)
						.join(" · ")}
				</p>
			) : null}

			{ctx && tree.property_keys.length === 0 ? (
				<button
					type="button"
					onClick={onAddKey}
					className="mt-1.5 text-xs text-primary hover:underline"
				>
					Define a property key first
				</button>
			) : null}
		</div>
	);
}

/** The chip that marks a row as not-yet-published. */
function StagedChip() {
	return (
		<span className="border border-primary/25 bg-primary/15 px-1.5 py-0.5 text-meta font-semibold uppercase leading-none text-primary">
			staged
		</span>
	);
}

function StagedRow({
	change,
	onDiscard,
}: {
	change: StagedChange;
	onDiscard: () => void;
}) {
	const verb =
		change.op === "added" ? "+" : change.op === "removed" ? "−" : "~";
	return (
		<div className="group flex items-start gap-2 border-b py-1.5 text-sm last:border-b-0">
			<span
				className={cn(
					"w-3 shrink-0 text-center font-mono",
					change.op === "removed" ? "text-destructive" : "text-primary",
				)}
			>
				{verb}
			</span>
			<span className="min-w-0 flex-1">
				<span className="truncate font-medium">{change.name}</span>
				<span className="ml-1.5 text-xs text-muted-foreground">
					{change.kind.replace("_", " ")}
				</span>
				{/* Dependents are named before the commit, never after. */}
				{change.dependents.length ? (
					<span className="block text-xs text-warning">
						still used by {change.dependents.join(", ")}
					</span>
				) : null}
			</span>
			<button
				type="button"
				onClick={onDiscard}
				title="Discard this one change"
				className="shrink-0 text-muted-foreground opacity-0 group-hover:opacity-100 hover:text-destructive"
			>
				<X className="h-3.5 w-3.5" />
			</button>
		</div>
	);
}

// ─────────────────────────────────────────────────────────────────────────────
// Helpers
// ─────────────────────────────────────────────────────────────────────────────

interface NamedType {
	id: string;
	name: string;
	property_mappings?: unknown[];
	source_node_types?: string[];
	target_node_types?: string[];
}

/** ME5 — staged rows sort first, then the rest alphabetically. */
function sortStagedFirst<T extends NamedType>(
	types: T[],
	stagedNames: Set<string>,
	kind: "node_type" | "edge_type",
): T[] {
	return [...types].sort((a, b) => {
		const aStaged = stagedNames.has(`${kind}:${a.name}`) ? 0 : 1;
		const bStaged = stagedNames.has(`${kind}:${b.name}`) ? 0 : 1;
		return aStaged - bStaged || a.name.localeCompare(b.name);
	});
}

function propertySummary(
	count: number,
	type: { property_mappings?: unknown[] },
): string {
	const names = (type.property_mappings ?? [])
		.map((m) => (m as { property_key?: { name?: string } }).property_key?.name)
		.filter(Boolean)
		.slice(0, 4);
	return `${count} props${names.length ? ` · ${names.join(" · ")}` : ""}${
		count > names.length ? " …" : ""
	}`;
}

/**
 * Export is a file, so it downloads as one. The registry is git
 * (share-a-model.md SM1) — there is nowhere to publish it to.
 */
async function downloadArtefact(
	username: string,
	graphSlug: string,
	model: GraphModelSummary,
) {
	try {
		const artefact = await modelsApi.exportModel(username, graphSlug, model.id);
		const blob = new Blob([JSON.stringify(artefact, null, 2)], {
			type: "application/json",
		});
		const url = URL.createObjectURL(blob);
		const a = document.createElement("a");
		a.href = url;
		a.download = `${model.name.toLowerCase().replace(/\s+/g, "-")}-${artefact.version ?? "draft"}.json`;
		a.click();
		URL.revokeObjectURL(url);
		toast.success(
			`${model.name} ${artefact.version ?? ""} exported — commit it to git.`,
		);
	} catch {
		// The client already toasted the engine's own message.
	}
}
