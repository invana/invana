/**
 * One model: its version state and actions, then Board (its types alone on the
 * schema board), Types (node and edge types as tables) and Versions (history
 * and a diff). The tab is in the URL (`?tab=`), Board by default.
 */

import { ModellerApp, type ModellerSelection } from "@invana/canvas-ui";
import { dataVar } from "@invana/styling/color";
import {
	Badge,
	Button,
	ConfirmDelete,
	EmptyState,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
	Tabs,
	TabsList,
	TabsTrigger,
} from "@invana/ui";
import { Plus, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { PageTitle } from "@/app/PageTitle";
import { ProblemAlert } from "@/app/ProblemAlert";
import { ErrorAlert, Loading, NotFound } from "@/app/states";
import { drawnVersion, hueOf, modelBoard } from "./board";
import { DeleteMenu } from "./DeleteMenu";
import { EdgeTypeCard } from "./EdgeTypeCard";
import { ExportMenu } from "./ExportMenu";
import { isNotFound } from "./isNotFound";
import { PublishDialog } from "./PublishDialog";
import { modelPaths } from "./paths";
import {
	type ModelInfo,
	useDraft,
	useDraftCheck,
	useModel,
	useVersionDiff,
	useVersions,
} from "./queries";
import { TypeCard } from "./TypeCard";
import { EdgeTypeDialog, NodeTypeDialog } from "./TypeDialogs";

const TONE = {
	added: "success",
	changed: "warning",
	removed: "destructive",
} as const;
type Tab = "board" | "types" | "versions";

function Header({ graph, model }: { graph: string; model: ModelInfo }) {
	const draft = useDraft(graph, model.name);
	const navigate = useNavigate();
	const [publishing, setPublishing] = useState(false);
	const [discarding, setDiscarding] = useState(false);
	return (
		<div className="flex flex-col gap-2">
			<PageTitle
				title={
					<span className="flex items-center gap-2.5">
						<span
							aria-hidden
							className="size-3 shrink-0 rounded-full"
							style={{ background: dataVar(hueOf(model.name)) }}
						/>
						{model.name}
					</span>
				}
				lead={
					<span className="flex flex-wrap items-center gap-2">
						{model.active && (
							<Badge tone="success">v{model.active} active</Badge>
						)}
						{model.draft && (
							<Badge tone="warning">
								v{model.draft} draft · {model.staged} staged
							</Badge>
						)}
						{model.description}
					</span>
				}
				actions={
					<>
						<ExportMenu graph={graph} model={model.name} />
						{!model.draft && (
							<Button
								variant="outline"
								size="sm"
								onClick={() => draft.mutate({ op: "start" })}
								disabled={draft.isPending}
							>
								Start a draft
							</Button>
						)}
						{model.draft && model.active && (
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
	const data = useMemo(() => modelBoard(model), [model]);
	const [selected, setSelected] = useState<ModellerSelection>(null);
	const type = selected?.kind === "node" ? selected.id.split(".")[1] : null;
	const edge = selected?.kind === "edge" ? selected.id.split(".")[1] : null;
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
				initialDetail="low"
				selected={selected}
				onSelect={setSelected}
				theme="tokens"
			/>
			{type && (
				<TypeCard
					graph={graph}
					model={model}
					type={type}
					onClose={() => setSelected(null)}
				/>
			)}
			{edge && (
				<EdgeTypeCard
					key={edge}
					graph={graph}
					model={model}
					edge={edge}
					onClose={() => setSelected(null)}
				/>
			)}
		</div>
	);
}

function TypesTab({ graph, model }: { graph: string; model: ModelInfo }) {
	const version = drawnVersion(model);
	const editable = model.draft !== null;
	const check = useDraftCheck(graph, model.name, model.draft !== null);
	const draft = useDraft(graph, model.name);
	const [adding, setAdding] = useState<"node" | "edge" | null>(null);
	const [removingType, setRemovingType] = useState<{
		op: "remove-node" | "remove-edge";
		key: string;
		name: string;
	} | null>(null);
	const staged = (name: string) =>
		check.data?.staged.filter(
			(c) => c.where === name || c.where.startsWith(`${name}.`),
		) ?? [];
	const stagedText = (name: string) => {
		const changes = staged(name);
		return changes.length ? `${changes.length} staged` : "—";
	};
	if (!version) return null;

	return (
		<div className="flex flex-col gap-6">
			<section className="flex flex-col gap-2">
				<div className="flex items-center gap-2">
					<h2 className="font-semibold">Node types</h2>
					<span className="text-muted-foreground text-sm">
						{version.node_types.length}
					</span>
					<span className="flex-1" />
					{editable && (
						<Button
							variant="outline"
							size="sm"
							onClick={() => setAdding("node")}
						>
							<Plus /> Add node type
						</Button>
					)}
				</div>
				<div className="rounded-control border">
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>Type</TableHead>
								<TableHead>Label in DB</TableHead>
								<TableHead>Key</TableHead>
								<TableHead>Properties</TableHead>
								<TableHead>In the draft</TableHead>
								{editable && <TableHead className="w-10" />}
							</TableRow>
						</TableHeader>
						<TableBody>
							{version.node_types.map((t) => (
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
									<TableCell
										className={
											staged(t.name).length
												? "text-warning"
												: "text-muted-foreground"
										}
									>
										{stagedText(t.name)}
									</TableCell>
									{editable && (
										<TableCell>
											<Button
												variant="ghost"
												size="icon-xs"
												aria-label={`Remove ${t.name}`}
												onClick={() =>
													setRemovingType({
														op: "remove-node",
														key: t.key,
														name: t.name,
													})
												}
											>
												<Trash2 />
											</Button>
										</TableCell>
									)}
								</TableRow>
							))}
						</TableBody>
					</Table>
				</div>
			</section>

			<section className="flex flex-col gap-2">
				<div className="flex items-center gap-2">
					<h2 className="font-semibold">Edge types</h2>
					<span className="text-muted-foreground text-sm">
						{version.edge_types.length}
					</span>
					<span className="flex-1" />
					{editable && (
						<Button
							variant="outline"
							size="sm"
							onClick={() => setAdding("edge")}
							disabled={version.node_types.length === 0}
						>
							<Plus /> Add edge type
						</Button>
					)}
				</div>
				<div className="rounded-control border">
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>Type</TableHead>
								<TableHead>Type in DB</TableHead>
								<TableHead>From → to</TableHead>
								<TableHead>Properties</TableHead>
								<TableHead>In the draft</TableHead>
								{editable && <TableHead className="w-10" />}
							</TableRow>
						</TableHeader>
						<TableBody>
							{version.edge_types.map((e) => (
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
										className={
											staged(e.name).length
												? "text-warning"
												: "text-muted-foreground"
										}
									>
										{stagedText(e.name)}
									</TableCell>
									{editable && (
										<TableCell>
											<Button
												variant="ghost"
												size="icon-xs"
												aria-label={`Remove ${e.name}`}
												onClick={() =>
													setRemovingType({
														op: "remove-edge",
														key: e.key,
														name: e.name,
													})
												}
											>
												<Trash2 />
											</Button>
										</TableCell>
									)}
								</TableRow>
							))}
						</TableBody>
					</Table>
				</div>
			</section>
			{draft.isError && (
				<ErrorAlert error={draft.error} title="That didn't work" />
			)}
			<ConfirmDelete
				light
				open={removingType !== null}
				onOpenChange={(o) => {
					if (!o) {
						setRemovingType(null);
						draft.reset();
					}
				}}
				title={`Remove ${removingType?.name ?? ""} from the draft?`}
				description="Only the draft changes; the active version keeps it until you publish."
				undoNote="Discard the draft to get it back."
				label="Remove"
				pending={draft.isPending}
				error={draft.error ? <ProblemAlert error={draft.error} /> : undefined}
				onConfirm={() => {
					if (removingType)
						draft.mutate(
							{ op: removingType.op, key: removingType.key },
							{ onSuccess: () => setRemovingType(null) },
						);
				}}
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
		</div>
	);
}

function VersionsTab({ graph, model }: { graph: string; model: ModelInfo }) {
	const versions = useVersions(graph, model.name);
	const [picked, setPicked] = useState<number | null>(null);
	const shown = picked ?? model.active ?? model.draft;
	const diff = useVersionDiff(graph, model.name, shown);
	const pickedVersion = versions.data?.find((v) => v.number === shown);

	return (
		<div className="flex flex-wrap gap-6">
			<ul className="flex w-full max-w-sm flex-col divide-y rounded-control border">
				{versions.data?.map((v) => (
					<li key={v.number}>
						<button
							type="button"
							onClick={() => setPicked(v.number)}
							className={`flex w-full flex-col gap-1 p-3 text-left hover:bg-accent ${v.number === shown ? "bg-accent shadow-[inset_2px_0_0_var(--color-primary)]" : ""}`}
						>
							<span className="flex items-center gap-2">
								<span className="font-semibold">v{v.number}</span>
								<Badge
									tone={
										v.state === "active"
											? "success"
											: v.state === "draft"
												? "warning"
												: "muted"
									}
								>
									{v.state}
								</Badge>
							</span>
							{v.note && <span>{v.note}</span>}
							<span className="text-muted-foreground text-sm">
								{v.published_at
									? `published by ${v.published_by ?? "someone"} · ${new Date(v.published_at).toLocaleString()}`
									: `started ${new Date(v.created_at).toLocaleString()}`}
							</span>
						</button>
					</li>
				))}
			</ul>
			<section className="flex min-w-0 flex-1 flex-col gap-2">
				<h2 className="font-semibold">
					v{shown} against {shown && shown > 1 ? `v${shown - 1}` : "nothing"}
					{pickedVersion && (
						<span className="ml-2 font-normal text-muted-foreground text-sm">
							{diff.data?.length ?? 0} changes
						</span>
					)}
				</h2>
				<div className="rounded-control border">
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>Change</TableHead>
								<TableHead>Where</TableHead>
								<TableHead>Before</TableHead>
								<TableHead>After</TableHead>
							</TableRow>
						</TableHeader>
						<TableBody>
							{diff.data?.map((c) => (
								<TableRow key={`${c.kind}:${c.where}`}>
									<TableCell>
										<Badge tone={TONE[c.kind]}>{c.kind}</Badge>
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
				</div>
			</section>
		</div>
	);
}

export function ModelPage() {
	const { graph = "", model: name = "" } = useParams();
	const [params, setParams] = useSearchParams();
	const model = useModel(graph, name);
	const tab = (params.get("tab") as Tab | null) ?? "board";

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

	return (
		<div className="flex h-full flex-col">
			<div className="flex flex-col gap-3 border-b px-6 pt-5">
				<Header graph={graph} model={model.data} />
				<Tabs value={tab} onValueChange={(v) => setParams({ tab: v })}>
					<TabsList>
						<TabsTrigger value="board">Board</TabsTrigger>
						<TabsTrigger value="types">Types</TabsTrigger>
						<TabsTrigger value="versions">Versions</TabsTrigger>
					</TabsList>
				</Tabs>
			</div>
			<div
				className={
					tab === "board"
						? "min-h-0 flex-1"
						: "min-h-0 flex-1 overflow-auto p-6"
				}
			>
				{tab === "board" && <BoardTab graph={graph} model={model.data} />}
				{tab === "types" && <TypesTab graph={graph} model={model.data} />}
				{tab === "versions" && <VersionsTab graph={graph} model={model.data} />}
			</div>
		</div>
	);
}
