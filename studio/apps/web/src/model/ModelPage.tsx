/**
 * One model, as the canvas boards "AirRoutes model" and "AirRoutes versions"
 * draw it: its name with its version badges, then Board (its types alone on
 * the schema board), Types (node and edge types as tables, with the engine's
 * counts in tiles under them) and Versions (a timeline and a diff against any
 * other version). The tab is in the URL (`?tab=`), Board by default.
 *
 * Every number is the engine's: per type and per model from
 * `…/models/{model}/counts`; Studio adds none of them up. Short of the wide
 * a model has no Start a draft button: the first edit opens its draft, and the
 * page says so, with Undo.
 */

import { ModellerApp, type ModellerSelection } from "@invana/canvas-ui";
import {
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
} from "@invana/forms";
import {
	Alert,
	Badge,
	Button,
	ConfirmDelete,
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuTrigger,
	EmptyState,
	MetricGrid,
	MetricTile,
	StatusDot,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import {
	ChevronDown,
	Download,
	MoreHorizontal,
	Plus,
	Upload,
	X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { clock, whenLower } from "@/app/ago";
import { count, PageTitle } from "@/app/PageTitle";
import { ProblemAlert } from "@/app/ProblemAlert";
import { StripTabs } from "@/app/pageParts";
import { usePageStatus } from "@/app/StatusBar";
import { ErrorAlert, Loading, NotFound } from "@/app/states";
import { UploadDialog } from "@/graphdata/UploadDialog";
import { drawnVersion, modelBoard, typeId } from "./board";
import { DeleteMenu } from "./DeleteMenu";
import { useEdgeTypeCard } from "./EdgeTypeCard";
import { ExportMenu } from "./ExportMenu";
import { isNotFound } from "./isNotFound";
import { ModelHue } from "./ModelHue";
import { PublishDialog } from "./PublishDialog";
import { modelPaths } from "./paths";
import { usePendingType, withPending } from "./pendingType";
import {
	downloadModel,
	type ModelInfo,
	useDraft,
	useDraftCheck,
	useModel,
	useModelCounts,
	useVersionDiff,
	useVersions,
} from "./queries";
import { changesTo, stagedText } from "./staged";
import { useTypeCard } from "./TypeCard";
import {
	DeleteTypeDialog,
	EdgeTypeDialog,
	NodeTypeDialog,
} from "./TypeDialogs";
import { newTypeIconPicker } from "./TypeIcon";

const TONE = {
	added: "success",
	changed: "warning",
	removed: "destructive",
} as const;
const STATE_TONE = {
	active: "success",
	draft: "warning",
} as const;
type Tab = "board" | "types" | "versions";

/** Today's time alone (`10:31`), else the day: a draft's start, as the Versions list says it. */
const timeOrDate = (iso: string) => {
	const text = whenLower(iso);
	return text.startsWith("today ") ? text.slice(6) : text;
};

/** "A and B", "A, B and C". */
const listed = (names: string[]) =>
	names.length < 2
		? (names[0] ?? "")
		: `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;

function Header({
	graph,
	model,
	light,
}: {
	graph: string;
	model: ModelInfo;
	/** Name and versions alone, as the Versions tab draws it. */
	light: boolean;
}) {
	const draft = useDraft(graph, model.name);
	const navigate = useNavigate();
	const [publishing, setPublishing] = useState(false);
	const [discarding, setDiscarding] = useState(false);
	const canDiscard = model.draft !== null && model.active !== null;
	return (
		<div className="flex flex-col gap-2">
			<PageTitle
				title={
					<span className="flex items-center gap-2.5">
						<ModelHue graph={graph} model={model} />
						{model.name}
					</span>
				}
				badges={
					<>
						{model.active && (
							<Badge tone="success" variant="soft" size="sm">
								v{model.active} active
							</Badge>
						)}
						{model.draft && (
							<Badge tone="warning" variant="soft" size="sm">
								v{model.draft} draft · {model.staged} staged
							</Badge>
						)}
					</>
				}
				lead={light ? undefined : model.description || undefined}
				actions={
					light ? undefined : (
						<>
							<ExportMenu
								graph={graph}
								model={model.name}
								active={model.active}
								draft={model.draft}
							/>
							{canDiscard && (
								<Button
									variant="outline"
									size="sm"
									onClick={() => setDiscarding(true)}
									disabled={draft.isPending}
								>
									Discard draft
								</Button>
							)}
							{model.draft && (
								<Button size="sm" onClick={() => setPublishing(true)}>
									Review and publish v{model.draft}
								</Button>
							)}
							<DeleteMenu
								graph={graph}
								target={{ kind: "model", name: model.name }}
								onDeleted={() => navigate(modelPaths.global(graph))}
							/>
						</>
					)
				}
			/>
			{draft.isError && (
				<ErrorAlert error={draft.error} title="That didn't work" />
			)}
			<ConfirmDelete
				open={discarding}
				onOpenChange={(open) => {
					setDiscarding(open);
					if (!open) draft.reset();
				}}
				title={`Discard ${model.name}'s draft v${model.draft ?? ""}?`}
				description={`Its ${model.staged} staged ${model.staged === 1 ? "change goes" : "changes go"}; v${model.active ?? ""} stays active.`}
				label="Discard draft"
				pending={draft.isPending}
				error={draft.error ? <ProblemAlert error={draft.error} /> : undefined}
				onConfirm={() =>
					draft.mutate(
						{ op: "discard" },
						{ onSuccess: () => setDiscarding(false) },
					)
				}
			/>
			{model.draft && (
				<PublishDialog
					graph={graph}
					model={model}
					open={publishing}
					onOpenChange={setPublishing}
				/>
			)}
		</div>
	);
}

function BoardTab({ graph, model }: { graph: string; model: ModelInfo }) {
	const [selected, setSelected] = useState<ModellerSelection>(null);
	// The node tool's type, placed on the board and named there; once staged its card opens.
	const types = usePendingType(
		graph,
		useMemo(() => [model], [model]),
		useCallback(
			(into: string, type: string) =>
				setSelected({ kind: "node", id: typeId(into, type) }),
			[],
		),
	);
	// The draft's staged changes mark the types it adds or changes.
	const staged = useDraftCheck(graph, model.name, model.draft !== null).data
		?.staged;
	const data = useMemo(
		() => withPending(modelBoard(model, staged), types.pending, [model], false),
		[model, staged, types.pending],
	);
	const type = selected?.kind === "node" ? selected.id.split(".")[1] : null;
	const edge = selected?.kind === "edge" ? selected.id.split(".")[1] : null;
	const deselect = () => setSelected(null);
	const edgeCard = useEdgeTypeCard({
		graph,
		model,
		edge,
		onClose: deselect,
	});
	const typeCard = useTypeCard({ graph, model, type, onClose: deselect });
	const card = typeCard ?? edgeCard;
	if (data.nodes.length === 0)
		return (
			<EmptyState
				title="No types yet"
				description="Add node types on the Types tab."
			/>
		);
	return (
		<div className="relative h-full min-h-[480px]">
			<ModellerApp
				data={data}
				summary={{
					title: model.name,
					facts: `${model.node_types} node · ${count(model.edge_types, "edge type")}`,
				}}
				initialDetail="low"
				addType={{
					label: "Node type (N)",
					hint: `Click to place one in ${model.name}`,
					onPlace: (at) => types.place(model.name, at),
					onName: types.name,
					onDrop: types.drop,
					iconPicker: newTypeIconPicker,
					onIcon: types.icon,
				}}
				selected={selected}
				onSelect={setSelected}
				theme="tokens"
				card={card}
			/>
			{types.iconError ? (
				<div className="-translate-x-1/2 absolute bottom-24 left-1/2 z-10">
					<ProblemAlert error={types.iconError} />
				</div>
			) : null}
		</div>
	);
}

/** + Add type ▾: a node type or an edge type, into the draft. */
function AddTypeMenu({
	model,
	hasNodeTypes,
	onAdd,
}: {
	model: string;
	hasNodeTypes: boolean;
	onAdd: (kind: "node" | "edge") => void;
}) {
	return (
		<DropdownMenu>
			<DropdownMenuTrigger asChild>
				<Button variant="outline" size="sm">
					<Plus /> Add type <ChevronDown />
				</Button>
			</DropdownMenuTrigger>
			<DropdownMenuContent align="end" className="w-80">
				<DropdownMenuItem onSelect={() => onAdd("node")}>
					<span className="flex flex-col">
						<span className="font-semibold">Node type</span>
						<span className="text-muted-foreground text-sm">
							A kind of node, mapped to a label in the database.
						</span>
					</span>
				</DropdownMenuItem>
				<DropdownMenuItem
					disabled={!hasNodeTypes}
					onSelect={() => onAdd("edge")}
				>
					<span className="flex flex-col">
						<span className="font-semibold">Edge type</span>
						<span className="text-muted-foreground text-sm">
							{hasNodeTypes
								? `A kind of edge between two node types of ${model}.`
								: "Add a node type first: an edge type joins two."}
						</span>
					</span>
				</DropdownMenuItem>
			</DropdownMenuContent>
		</DropdownMenu>
	);
}

function TypesTab({ graph, model }: { graph: string; model: ModelInfo }) {
	const version = drawnVersion(model);
	const editable = model.draft !== null;
	const check = useDraftCheck(graph, model.name, model.draft !== null);
	const counts = useModelCounts(graph, model.name);
	const draft = useDraft(graph, model.name);
	const [adding, setAdding] = useState<"node" | "edge" | null>(null);
	const [uploading, setUploading] = useState<{ type?: string } | null>(null);
	const [removingEdge, setRemovingEdge] = useState<{
		key: string;
		name: string;
	} | null>(null);
	const [deletingNode, setDeletingNode] = useState<{
		key: string;
		name: string;
	} | null>(null);
	const published = new Set(
		model.active_version?.node_types.map((t) => t.name) ?? [],
	);
	const records = (kind: "node" | "edge", type: string) =>
		counts.data?.types.find((c) => c.kind === kind && c.type === type)?.count;
	const staged = (name: string) =>
		stagedText(changesTo(check.data?.staged, name));
	const stagedCell = (name: string) => {
		const text = staged(name);
		return (
			<TableCell className={text ? "text-warning" : "text-muted-foreground"}>
				{text ?? "—"}
			</TableCell>
		);
	};
	/** The row's ⋯: load data into a type, and delete it from the draft. */
	const rowMenu = (
		name: string,
		items: { load?: boolean; remove?: () => void },
	) =>
		(items.load || items.remove) && (
			<TableCell className="w-10">
				<DropdownMenu>
					<DropdownMenuTrigger asChild>
						<Button
							variant="ghost"
							size="icon-xs"
							aria-label={`Actions for ${name}`}
						>
							<MoreHorizontal />
						</Button>
					</DropdownMenuTrigger>
					<DropdownMenuContent align="end">
						{items.load && (
							<DropdownMenuItem onSelect={() => setUploading({ type: name })}>
								<Upload /> Load into {name}
							</DropdownMenuItem>
						)}
						{items.remove && (
							<DropdownMenuItem
								className="text-destructive focus:text-destructive"
								onSelect={items.remove}
							>
								Delete from draft
							</DropdownMenuItem>
						)}
					</DropdownMenuContent>
				</DropdownMenu>
			</TableCell>
		);
	if (!version) return null;
	const c = counts.data;

	return (
		<div className="flex flex-col gap-5">
			<section className="flex flex-col gap-2">
				<div className="flex items-center gap-2">
					<h2 className="font-semibold">Node types</h2>
					<span className="text-muted-foreground text-sm">
						{version.node_types.length}
					</span>
					<span className="flex-1" />
					<AddTypeMenu
						model={model.name}
						hasNodeTypes={version.node_types.length > 0}
						onAdd={setAdding}
					/>
				</div>
				<Table>
					<TableHeader>
						<TableRow>
							<TableHead>Type</TableHead>
							<TableHead>Label in DB</TableHead>
							<TableHead>Key</TableHead>
							<TableHead>Properties</TableHead>
							<TableHead>Records</TableHead>
							<TableHead>In the draft</TableHead>
							<TableHead className="w-10">
								<span className="sr-only">Actions</span>
							</TableHead>
						</TableRow>
					</TableHeader>
					<TableBody>
						{version.node_types.map((t) => {
							const n = records("node", t.name);
							return (
								<TableRow key={t.key}>
									<TableCell>
										<Link
											to={modelPaths.type(graph, model.name, t.key)}
											className="font-semibold hover:underline"
										>
											{t.name}
										</Link>
									</TableCell>
									<TableCell className="font-mono text-muted-foreground">
										{t.label}
									</TableCell>
									<TableCell>
										{t.properties.find((p) => p.key)?.name ?? "—"}
									</TableCell>
									<TableCell>{t.properties.length}</TableCell>
									<TableCell>
										{n === undefined ? (
											<span className="text-muted-foreground">—</span>
										) : (
											<Link to={modelPaths.records(graph, model.name, t.name)}>
												{n.toLocaleString()}
											</Link>
										)}
									</TableCell>
									{stagedCell(t.name)}
									{rowMenu(t.name, {
										load: published.has(t.name),
										remove: editable
											? () => setDeletingNode({ key: t.key, name: t.name })
											: undefined,
									})}
								</TableRow>
							);
						})}
					</TableBody>
				</Table>
			</section>

			<section className="flex flex-col gap-2">
				<div className="flex items-center gap-2">
					<h2 className="font-semibold">Edge types</h2>
					<span className="text-muted-foreground text-sm">
						{version.edge_types.length}
					</span>
				</div>
				<Table>
					<TableHeader>
						<TableRow>
							<TableHead>Type</TableHead>
							<TableHead>Type in DB</TableHead>
							<TableHead>From → to</TableHead>
							<TableHead>Properties</TableHead>
							<TableHead>Records</TableHead>
							<TableHead>In the draft</TableHead>
							<TableHead className="w-10">
								<span className="sr-only">Actions</span>
							</TableHead>
						</TableRow>
					</TableHeader>
					<TableBody>
						{version.edge_types.map((e) => {
							const n = records("edge", e.name);
							return (
								<TableRow key={e.key}>
									<TableCell className="font-semibold">{e.name}</TableCell>
									<TableCell className="font-mono text-muted-foreground">
										{e.type}
									</TableCell>
									<TableCell>
										{e.source} → {e.target}
									</TableCell>
									<TableCell>{e.properties.length}</TableCell>
									<TableCell
										className={n === undefined ? "text-muted-foreground" : ""}
									>
										{n === undefined ? "—" : n.toLocaleString()}
									</TableCell>
									{stagedCell(e.name)}
									{rowMenu(e.name, {
										remove: editable
											? () => setRemovingEdge({ key: e.key, name: e.name })
											: undefined,
									})}
								</TableRow>
							);
						})}
					</TableBody>
				</Table>
			</section>

			{c && (
				<MetricGrid minTileWidth={240}>
					<MetricTile
						variant="figure"
						label="Records"
						value={c.records.toLocaleString()}
						caption={`counted from the graph at ${clock(c.counted_at)}`}
					/>
					<MetricTile
						variant="figure"
						label="Stitches"
						value={c.stitches.toLocaleString()}
						caption={
							c.stitched_to.length ? `to ${listed(c.stitched_to)}` : undefined
						}
					/>
					<MetricTile
						variant="figure"
						label="Worlds that see it"
						value={`${c.worlds.seeing} of ${c.worlds.of}`}
						caption={
							c.worlds.hidden_in.length
								? `hidden in ${listed(c.worlds.hidden_in)}`
								: undefined
						}
					/>
				</MetricGrid>
			)}

			{draft.isError && (
				<ErrorAlert error={draft.error} title="That didn't work" />
			)}
			<ConfirmDelete
				light
				open={removingEdge !== null}
				onOpenChange={(o) => {
					if (!o) {
						setRemovingEdge(null);
						draft.reset();
					}
				}}
				title={`Delete ${removingEdge?.name ?? ""} from the draft?`}
				description="Only the draft changes; the active version keeps it until you publish."
				undoNote="Discard the draft to get it back."
				label="Delete from draft"
				pending={draft.isPending}
				error={draft.error ? <ProblemAlert error={draft.error} /> : undefined}
				onConfirm={() => {
					if (removingEdge)
						draft.mutate(
							{ op: "remove-edge", key: removingEdge.key },
							{ onSuccess: () => setRemovingEdge(null) },
						);
				}}
			/>
			<DeleteTypeDialog
				graph={graph}
				model={model}
				type={deletingNode}
				inActive={deletingNode ? published.has(deletingNode.name) : true}
				open={deletingNode !== null}
				onOpenChange={(o) => !o && setDeletingNode(null)}
			/>
			<NodeTypeDialog
				graph={graph}
				model={model}
				open={adding === "node"}
				onOpenChange={(o) => !o && setAdding(null)}
			/>
			<EdgeTypeDialog
				graph={graph}
				model={model}
				open={adding === "edge"}
				onOpenChange={(o) => !o && setAdding(null)}
			/>
			{uploading && (
				<UploadDialog
					graph={graph}
					into={
						uploading.type
							? { model: model.name, type: uploading.type }
							: undefined
					}
					onClose={() => setUploading(null)}
				/>
			)}
		</div>
	);
}

function VersionsTab({ graph, model }: { graph: string; model: ModelInfo }) {
	const versions = useVersions(graph, model.name);
	const [picked, setPicked] = useState<number | null>(null);
	const [against, setAgainst] = useState<number | undefined>(undefined);
	const shown = picked ?? model.active ?? model.draft;
	// The version before the one shown, unless another is picked.
	const previous = versions.data
		?.map((v) => v.number)
		.filter((n) => shown !== null && n < shown)
		.sort((a, b) => b - a)[0];
	const before = against ?? previous;
	const start = useDraft(graph, model.name);
	const diff = useVersionDiff(graph, model.name, shown, before);
	const pickedVersion = versions.data?.find((v) => v.number === shown);
	const others = versions.data?.filter((v) => v.number !== shown) ?? [];
	const tally = (kind: keyof typeof TONE) =>
		`${diff.data?.filter((c) => c.kind === kind).length ?? 0} ${kind}`;

	return (
		<div className="flex min-h-full flex-wrap">
			<section
				aria-label="Versions"
				className="flex w-full flex-col py-4 pr-4 pl-6 @compact/main:w-[420px] @compact/main:border-r"
			>
				{versions.data?.map((v) => (
					<button
						key={v.number}
						type="button"
						onClick={() => {
							setPicked(v.number);
							setAgainst(undefined);
						}}
						className={`flex gap-3 border-b p-3 text-left hover:bg-accent ${v.number === shown ? "bg-accent shadow-[inset_2px_0_0_var(--color-primary)]" : ""}`}
					>
						<span className="pt-1">
							<StatusDot
								tone={STATE_TONE[v.state as keyof typeof STATE_TONE] ?? "muted"}
								size="sm"
							/>
						</span>
						<span className="flex flex-col gap-1">
							<span className="flex items-center gap-2">
								<span className="font-semibold">v{v.number}</span>
								<span
									className={`text-sm ${v.state === "active" ? "text-success" : v.state === "draft" ? "text-warning" : "text-muted-foreground"}`}
								>
									{v.state}
								</span>
							</span>
							{v.note ? (
								<span>{v.note}</span>
							) : (
								v.state === "draft" && <span>{model.staged} staged</span>
							)}
							<span className="text-muted-foreground text-sm">
								{v.published_at
									? `published${v.published_by_name ? ` by ${v.published_by_name}` : ""} · ${whenLower(v.published_at)}`
									: `started${v.created_by_name ? ` by ${v.created_by_name}` : ""} · ${timeOrDate(v.created_at)}`}
							</span>
						</span>
					</button>
				))}
			</section>
			<section
				aria-label="Diff"
				className="flex min-w-0 flex-1 basis-[600px] flex-col gap-3 px-6 py-4"
			>
				<div className="flex flex-wrap items-center gap-2">
					<h2 className="font-semibold">v{shown} against</h2>
					{others.length > 0 ? (
						<Select
							value={before ? String(before) : undefined}
							onValueChange={(v) => setAgainst(Number(v))}
						>
							<SelectTrigger
								triggerSize="sm"
								aria-label="Against"
								className="w-24"
							>
								<SelectValue placeholder="nothing" />
							</SelectTrigger>
							<SelectContent>
								{others.map((v) => (
									<SelectItem key={v.number} value={String(v.number)}>
										v{v.number}
									</SelectItem>
								))}
							</SelectContent>
						</Select>
					) : (
						<span className="text-muted-foreground">nothing</span>
					)}
					{diff.data && (
						<span className="text-muted-foreground text-sm">
							{tally("added")} · {tally("changed")} · {tally("removed")}
						</span>
					)}
					<span className="flex-1" />
					{shown && (
						<Button
							variant="ghost"
							size="sm"
							onClick={() =>
								void downloadModel(graph, model.name, "linkml", "turtle", shown)
							}
						>
							<Download /> v{shown} as LinkML
						</Button>
					)}
					{pickedVersion?.state === "retired" && model.draft === null && (
						<Button
							variant="outline"
							size="sm"
							disabled={start.isPending}
							onClick={() =>
								start.mutate({ op: "start", from: pickedVersion.number })
							}
						>
							Start a draft from v{pickedVersion.number}
						</Button>
					)}
				</div>
				<Table>
					<TableHeader>
						<TableRow>
							<TableHead>Change</TableHead>
							<TableHead>Where</TableHead>
							<TableHead>{before ? `v${before}` : "Before"}</TableHead>
							<TableHead>v{shown}</TableHead>
						</TableRow>
					</TableHeader>
					<TableBody>
						{diff.data?.map((c) => (
							<TableRow key={`${c.kind}:${c.where}`}>
								<TableCell>
									<Badge tone={TONE[c.kind]} variant="soft" size="xs">
										{c.kind}
									</Badge>
								</TableCell>
								<TableCell className="font-semibold">{c.where}</TableCell>
								<TableCell className="text-muted-foreground">
									{c.before ?? "—"}
								</TableCell>
								<TableCell>{c.after ?? "—"}</TableCell>
							</TableRow>
						))}
					</TableBody>
				</Table>
				{pickedVersion?.published_at && (
					<div className="flex flex-col gap-1 border p-3">
						<span className="text-muted-foreground text-sm">
							Published
							{pickedVersion.published_by_name
								? ` by ${pickedVersion.published_by_name}`
								: ""}{" "}
							· {whenLower(pickedVersion.published_at)}
						</span>
						{pickedVersion.note && <span>“{pickedVersion.note}”</span>}
					</div>
				)}
			</section>
		</div>
	);
}

/**
 * The first edit to a published model opens its draft; this says so, with Undo.
 * A draft is that fresh when it appeared while this page was open, or was
 * started under a minute ago with something staged.
 */
function FirstEditBanner({
	graph,
	model,
}: {
	graph: string;
	model: ModelInfo;
}) {
	const versions = useVersions(graph, model.name);
	const draft = useDraft(graph, model.name);
	const seen = useRef<number | null | undefined>(undefined);
	const [fresh, setFresh] = useState<number | null>(null);
	const [dismissed, setDismissed] = useState<number | null>(null);
	useEffect(() => {
		// null -> a number while mounted: the draft was opened from this page.
		if (seen.current === null && model.draft !== null) setFresh(model.draft);
		seen.current = model.draft;
	}, [model.draft]);
	const started = versions.data?.find(
		(v) => v.number === model.draft,
	)?.created_at;
	const justStarted =
		started !== undefined &&
		model.staged >= 1 &&
		Date.now() - new Date(started).getTime() < 60_000;
	if (
		model.active === null ||
		model.draft === null ||
		dismissed === model.draft ||
		(fresh !== model.draft && !justStarted)
	)
		return null;
	return (
		<Alert
			tone="info"
			className="absolute bottom-16 left-1/2 flex w-fit max-w-[90%] -translate-x-1/2 items-center gap-3 py-2"
		>
			<span>
				{model.name} v{model.active} is published, so this opened{" "}
				<b>
					{model.name} v{model.draft} draft
				</b>
				. v{model.active} stays active until you publish.
			</span>
			<Button
				variant="ghost"
				size="sm"
				disabled={draft.isPending}
				onClick={() => draft.mutate({ op: "discard" })}
			>
				Undo
			</Button>
			<Button
				variant="ghost"
				size="icon-xs"
				aria-label="Dismiss"
				onClick={() => setDismissed(model.draft)}
			>
				<X />
			</Button>
		</Alert>
	);
}

export function ModelPage() {
	const { graph = "", model: name = "" } = useParams();
	const [params, setParams] = useSearchParams();
	const model = useModel(graph, name);
	const versions = useVersions(graph, name);
	const tab = (params.get("tab") as Tab | null) ?? "board";
	const info = model.data;
	const check = useDraftCheck(graph, name, Boolean(info?.draft));
	const issues = check.data?.issues.length;
	usePageStatus(
		info
			? `${info.name} · ${info.node_types} node · ${count(info.edge_types, "edge type")}`
			: null,
		info?.draft
			? `v${info.draft} draft · ${info.staged} staged${issues === undefined ? "" : issues ? ` · ${count(issues, "issue")}` : " · valid"}`
			: undefined,
		issues ? "destructive" : issues === 0 ? "success" : "warning",
	);

	if (model.isPending) return <Loading />;
	if (model.isError)
		return isNotFound(model.error) ? (
			<NotFound
				thing="Model"
				backTo={modelPaths.global(graph)}
				backLabel="Global model"
			/>
		) : (
			<div className="p-6">
				<ErrorAlert error={model.error} onRetry={() => void model.refetch()} />
			</div>
		);

	const m = model.data;
	return (
		<div className="relative flex h-full flex-col">
			<div className="flex flex-col gap-3 border-b px-6 pt-5">
				<Header graph={graph} model={m} light={tab === "versions"} />
				<div className="flex flex-wrap items-center gap-3">
					{/* The tabs start at the heading's left edge, as the boards draw them. */}
					<div className="[&_[role=tablist]]:px-0">
						<StripTabs
							value={tab}
							onValueChange={(v) => setParams({ tab: v })}
							tabs={[
								{ key: "board", label: "Board" },
								{ key: "types", label: "Types" },
								{
									key: "versions",
									label: "Versions",
									count:
										versions.data === undefined
											? undefined
											: `· ${versions.data.length}`,
								},
							]}
						/>
					</div>
					{tab === "types" && (
						<span className="ml-auto text-muted-foreground text-sm">
							{m.draft
								? `Showing the draft (v${m.draft}) · staged rows are marked`
								: `Showing v${m.active}, the active version`}
						</span>
					)}
				</div>
			</div>
			<div
				className={
					tab === "board"
						? "min-h-0 flex-1"
						: tab === "types"
							? "min-h-0 flex-1 overflow-auto px-6 py-4"
							: "min-h-0 flex-1 overflow-auto"
				}
			>
				{tab === "board" && <BoardTab graph={graph} model={m} />}
				{tab === "types" && <TypesTab graph={graph} model={m} />}
				{tab === "versions" && <VersionsTab graph={graph} model={m} />}
			</div>
			<FirstEditBanner graph={graph} model={m} />
		</div>
	);
}
