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
	useModelLinksQuery,
	useModelVersionQuery,
	useModelVersionsQuery,
	useModelsQuery,
	useRemoveLinkMutation,
	useStagedSetQuery,
	useVersionDiffQuery,
} from "@/hooks/queries/useModels";
import { CompatibilityBanner } from "@/pages/graphs-detail/features/connect-and-model/CompatibilityBanner";
import { DeclareLinkDialog } from "@/pages/graphs-detail/features/connect-and-model/DeclareLinkDialog";
import { DeleteModelDialog } from "@/pages/graphs-detail/features/connect-and-model/DeleteModelDialog";
import { EdgeTypeFormDialog } from "@/pages/graphs-detail/features/connect-and-model/EdgeTypeFormDialog";
import { ImportModelDialog } from "@/pages/graphs-detail/features/connect-and-model/ImportModelDialog";
import { ModelFormDialog } from "@/pages/graphs-detail/features/connect-and-model/ModelFormDialog";
import { NodeTypeFormDialog } from "@/pages/graphs-detail/features/connect-and-model/NodeTypeFormDialog";
import { PropertyEditor } from "@/pages/graphs-detail/features/connect-and-model/PropertyEditor";
import { PropertyKeyFormDialog } from "@/pages/graphs-detail/features/connect-and-model/PropertyKeyFormDialog";
import { PropertyMappingTable } from "@/pages/graphs-detail/features/connect-and-model/PropertyMappingTable";
import type { ModelEditCtx } from "@/pages/graphs-detail/features/connect-and-model/editing";
import { ListPanelChrome } from "@/pages/graphs-detail/shared/ListPanel";
import {
	PanelActionBar,
	PanelCrumbs,
	PanelSection,
	PanelStatusBar,
	StatusCount,
	StatusCrumb,
} from "@/pages/graphs-detail/shared/PanelChrome";
import { WorkRow } from "@/pages/graphs-detail/shared/WorkRow";
import { modelsApi } from "@/services/api/models";
import type {
	GraphModelSummary,
	LinkKind,
	ModelLink,
	StagedChange,
	StagedSet,
} from "@/types/models";
import type { GraphVersionResponse } from "@/types/schemas";
import {
	Button,
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuTrigger,
	Spinner,
	cn,
} from "@invana/ui";
import {
	Boxes,
	Check,
	Download,
	Lock,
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

export interface ModelSelection {
	kind: "node_type" | "edge_type";
	name: string;
}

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
				tab={{
					value: "model",
					label: selected ? (
						<PanelCrumbs trail={["Model", selected.name]} />
					) : (
						"Model"
					),
					icon: Boxes,
				}}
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
								username={username}
								graphSlug={graphSlug}
								model={selected}
								selection={selection}
								onSelect={onSelect}
								onBack={() => {
									onSelectModel(null);
									onSelect(null);
								}}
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
	onClick,
}: {
	model: GraphModelSummary;
	onClick: () => void;
}) {
	const active = model.active_version?.version;
	return (
		<WorkRow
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
	onBack,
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
	onBack: () => void;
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

	return (
		<div className="flex h-full min-h-0 flex-col">
			<div className="flex items-center gap-2 border-b px-3 py-1.5">
				<button
					type="button"
					onClick={onBack}
					className="shrink-0 text-sm text-muted-foreground hover:text-foreground"
				>
					← Models
				</button>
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

			<div className="min-h-0 flex-1 overflow-y-auto">
				{/* Renders nothing when the bound database's version is inside the
				    connector's tested window. When it is not, writes are blocked
				    server-side, and this is where a person finds that out — at the
				    surface that would otherwise refuse their save
				    (docs/for-developers/modules/graph-connectors/features/capabilities.md). */}
				{connection ? (
					<div className="px-3 pt-2.5">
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
					<div className="flex items-start gap-2 border-b px-3 py-2.5 text-xs">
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

				<PanelSection
					title="Node types"
					hint={`${nodeTypes.length}`}
					action={
						<AddButton
							onClick={() => void authoring("node")}
							title={
								ctx
									? "Add a node type — or draw one on the canvas"
									: "Add a node type — this opens a draft first"
							}
						/>
					}
				>
					{nodeTypes.length === 0 ? (
						<p className="text-sm text-muted-foreground">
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
				</PanelSection>

				<PanelSection
					title="Edge types"
					hint={`${edgeTypes.length}`}
					action={
						<AddButton
							onClick={() => void authoring("edge")}
							title={
								ctx
									? "Declare an edge type — or drag one type onto another"
									: "Declare an edge type — this opens a draft first"
							}
						/>
					}
				>
					{edgeTypes.length === 0 ? (
						<p className="text-sm text-muted-foreground">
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
				</PanelSection>

				{/* Stitching lives here, on the model it is about (stitch-models.md).
				    A link joins two models, so neither owns it — but *declaring* one
				    always starts from a type you already have selected, and asking for
				    that side again from an empty dropdown asks the user to re-answer a
				    question they just answered. The union the links imply is a page,
				    not a row in this list: it belongs to no model. */}
				<ModelLinksSection
					username={username}
					graphSlug={graphSlug}
					versionId={active?.id ?? null}
					selection={selection}
					onOpenGlobalModel={onOpenGlobalModel}
				/>

				{/* Type detail: properties, keys and constraints — inspect by default,
				    edit while drafting (domain-models.md · Surfaces). It sits under the
				    lists rather than replacing them, so the shape of the model stays
				    on screen while one type is being worked on. */}
				{selection && tree ? (
					<TypeDetail
						tree={tree}
						selection={selection}
						ctx={ctx}
						onOpenCanvas={onOpenCanvas}
						onAddKey={() => void authoring("key")}
						onOpenDraft={() =>
							createDraft.mutate(
								{ modelId: model.id, basedOn: active?.version ?? null },
								{ onSuccess: (v) => setFreshDraftId(v.id) },
							)
						}
					/>
				) : null}

				<PanelSection
					title="Keys"
					hint={`${tree?.property_keys.length ?? 0}`}
					action={
						<AddButton
							onClick={() => void authoring("key")}
							title="A property key is global to the version; types map to it"
						/>
					}
				>
					{(tree?.property_keys ?? []).length === 0 ? (
						<p className="text-sm text-muted-foreground">
							No property keys yet. A key is defined once per version and mapped
							onto the types that carry it.
						</p>
					) : (
						<p className="truncate text-sm text-muted-foreground">
							{(tree?.property_keys ?? [])
								.slice(0, 12)
								.map((k) => k.name)
								.join(" · ")}
							{(tree?.property_keys ?? []).length > 12 ? " …" : ""}
						</p>
					)}
				</PanelSection>

				{stagedSet && stagedSet.count > 0 ? (
					<PanelSection
						title="Staged"
						hint={`${stagedSet.count} on ${stagedSet.version_id ? `v${draft?.version ?? "draft"}` : "the draft"}`}
					>
						{stagedSet.changes.map((change) => (
							<StagedRow
								key={change.id}
								change={change}
								onDiscard={() =>
									discardOne.mutate({
										modelId: model.id,
										changeId: change.id,
									})
								}
							/>
						))}
					</PanelSection>
				) : null}
			</div>

			<PanelActionBar
				actions={[
					...(draft
						? [
								{
									key: "commit",
									label: `Publish ${draft.version ? `v${draft.version}` : "draft"}`,
									icon: Check,
									primary: true,
									disabled: !stagedSet?.can_commit || commit.isPending,
									// The action says why rather than going quiet (ME5).
									title: stagedSet?.reason ?? "Commit the staged set",
									onClick: () => commit.mutate({ modelId: model.id }),
								},
								{
									key: "discard",
									label: "Discard",
									icon: RotateCcw,
									disabled: !stagedSet?.count || discardAll.isPending,
									title: stagedSet?.count
										? "Put the draft back to the published version"
										: "Nothing staged to discard",
									onClick: () => discardAll.mutate(model.id),
								},
							]
						: [
								{
									key: "draft",
									label: "New draft",
									icon: Plus,
									primary: true,
									title:
										"Open the next draft — a published version never changes",
									onClick: () =>
										createDraft.mutate({
											modelId: model.id,
											basedOn: active?.version ?? null,
										}),
								},
							]),
					{
						key: "edit-model",
						label: "Edit",
						icon: Pencil,
						title: "Rename it, or change its description and validation mode",
						onClick: onEditModel,
					},
					{
						key: "export",
						label: "Export",
						icon: Download,
						disabled: !active,
						title: active
							? "One file — package id and content hash travel with it"
							: "Nothing published to export yet",
						onClick: () => downloadArtefact(username, graphSlug, model),
					},
					{
						key: "delete-model",
						label: "Delete",
						icon: Trash2,
						trailing: true,
						title: "Delete this model and every version of it",
						onClick: onDeleteModel,
					},
					...(onIntrospect
						? [
								{
									key: "introspect",
									label: isIntrospecting ? "Reading…" : "Introspect",
									icon: Sparkles,
									trailing: true,
									disabled: isIntrospecting,
									title:
										"Read what the database actually holds — the mirror, never the model",
									onClick: onIntrospect,
								},
							]
						: []),
				]}
			/>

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

/** `+ add` — the same affordance on every section that has one. */
function AddButton({ onClick, title }: { onClick: () => void; title: string }) {
	return (
		<Button
			size="sm"
			variant="ghost"
			className="h-6 px-1.5 text-xs"
			onClick={onClick}
			title={title}
		>
			<Plus className="h-3.5 w-3.5" /> add
		</Button>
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
	onOpenCanvas,
	onAddKey,
	onOpenDraft,
}: {
	tree: GraphVersionResponse;
	selection: ModelSelection;
	ctx: ModelEditCtx | undefined;
	onOpenCanvas: () => void;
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
		<PanelSection
			title={type.name}
			hint={node ? "node type" : "edge type"}
			action={
				<Button
					size="sm"
					variant="ghost"
					className="h-6 px-1.5 text-xs"
					onClick={onOpenCanvas}
					title="Open it on the canvas — the full form spans the column there"
				>
					open
				</Button>
			}
		>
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
		</PanelSection>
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

/**
 * One model's links, and the way to declare another.
 *
 * A link joins **two** models, so this lists every link that touches the one on
 * screen — from either side — rather than pretending the model owns them. What
 * the model *does* own is the starting point: `add` is offered only while a node
 * type is selected, and the dialog opens with that type already filled in as the
 * source (stitch-models.md ST1 — declared, never inferred, and never re-asked).
 *
 * **Both kinds are declared from here** (ST11). An anchor and a relationship
 * link start from the same selected type and differ only in what the dialog
 * then asks for — an identity property, or an edge type and its dataset — so
 * `add` names the two rather than sending one of them somewhere else.
 */
function ModelLinksSection({
	username,
	graphSlug,
	versionId,
	selection,
	onOpenGlobalModel,
}: {
	username: string;
	graphSlug: string;
	/** The published version whose types can be linked. Drafts cannot (ST8). */
	versionId: string | null;
	selection: ModelSelection | null;
	onOpenGlobalModel?: () => void;
}) {
	const [declaring, setDeclaring] = useState<LinkKind | null>(null);
	const links = useModelLinksQuery(username, graphSlug);
	const remove = useRemoveLinkMutation(username, graphSlug);

	// Both directions. `Article ≡ Stock` is the same fact whether you are looking
	// at the news model or the market one.
	const mine = (links.data ?? []).filter(
		(l: ModelLink) =>
			l.source_version_id === versionId || l.target_version_id === versionId,
	);

	const canDeclare =
		!!versionId && selection?.kind === "node_type" && !!selection.name;
	const sourceKey = canDeclare ? `${versionId}::${selection.name}` : undefined;

	return (
		<>
			<PanelSection
				title="Links"
				hint={`${mine.length}`}
				action={
					canDeclare ? (
						<DropdownMenu>
							<DropdownMenuTrigger asChild>
								<Button
									size="sm"
									variant="ghost"
									className="h-6 px-1.5 text-xs"
									title={`Link ${selection.name} to a type in another model`}
								>
									<Plus className="h-3.5 w-3.5" /> add
								</Button>
							</DropdownMenuTrigger>
							<DropdownMenuContent align="end">
								<DropdownMenuItem onClick={() => setDeclaring("anchor")}>
									Anchor — same entity, matched on a property
								</DropdownMenuItem>
								<DropdownMenuItem onClick={() => setDeclaring("relationship")}>
									Relationship — an edge type, records from a dataset
								</DropdownMenuItem>
							</DropdownMenuContent>
						</DropdownMenu>
					) : undefined
				}
			>
				{mine.length === 0 ? (
					<p className="text-sm text-muted-foreground">
						{versionId
							? canDeclare
								? `Nothing linked. ${selection.name} can be anchored to a type in another published model — both nodes stay, nothing merges — or given an edge type to one.`
								: "Nothing linked. Select a node type to link it to another published model."
							: "Links bind published versions. Publish this model first (ST8)."}
					</p>
				) : (
					mine.map((link: ModelLink) => (
						<WorkRow
							key={link.id}
							tone={link.kind === "anchor" ? "info" : "muted"}
							title={`${link.source_model ?? "?"}.${link.source_type} ${
								link.kind === "anchor" ? "≡" : `-[${link.edge_type}]->`
							} ${link.target_model ?? "?"}.${link.target_type}`}
							subtitle={
								link.kind === "anchor"
									? `on ${link.identity_property} · ${link.identity_match}`
									: link.description || "records arrive in a dataset"
							}
							status={link.kind}
							actions={
								<Button
									variant="ghost"
									size="icon-xs"
									title="Remove this link — the union stops spanning that pair"
									onClick={() => remove.mutate(link.id)}
								>
									<Trash2 />
								</Button>
							}
						/>
					))
				)}
				{onOpenGlobalModel ? (
					<button
						type="button"
						onClick={onOpenGlobalModel}
						className="mt-1 text-meta text-primary hover:underline"
					>
						Open the global model
					</button>
				) : null}
			</PanelSection>

			<DeclareLinkDialog
				kind={declaring}
				username={username}
				graphSlug={graphSlug}
				sourceKey={sourceKey}
				onClose={() => setDeclaring(null)}
			/>
		</>
	);
}
