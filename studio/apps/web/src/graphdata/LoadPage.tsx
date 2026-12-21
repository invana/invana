/**
 * One load, as canvas board *One load* (`load`) draws it: its source, state
 * and what it read and wrote, by whom and when; its tiles (every number the
 * engine's); its Changes, Refused rows and Columns; beside them the reasons
 * rows were refused, what Undo would do (read against the graph now) and its
 * steps. It polls while the load runs. The file and the refused rows download
 * through the signed-in client; Undo load asks first, then opens the undo load.
 */

import {
	Badge,
	Button,
	linkVariants,
	MetricGrid,
	MetricTile,
	MultiFilterChip,
	SearchInput,
	StatusDot,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
	Tabs,
	TabsContent,
	TabsList,
	TabsTrigger,
} from "@invana/ui";
import {
	ChevronLeft,
	ChevronRight,
	Database,
	Download,
	GitMerge,
	Pencil,
	Undo2,
	Upload,
} from "lucide-react";
import { type ReactNode, useDeferredValue, useState } from "react";
import { Link, useParams } from "react-router";
import { clock, whenLower } from "@/app/ago";
import { useCrumbName } from "@/app/crumbNames";
import { PageTitle } from "@/app/PageTitle";
import { usePageStatus } from "@/app/StatusBar";
import { ErrorAlert, Loading, NotFound } from "@/app/states";
import { took } from "@/conversations/format";
import { isNotFound } from "@/model/isNotFound";
import { modelPaths } from "@/model/paths";
import { useGraph, useModel } from "@/model/queries";
import { counted, shown, when } from "./format";
import { FROM_A_SOURCE, LoadStateBadge } from "./LoadsPage";
import { LoadWarnings } from "./LoadWarnings";
import {
	type ChangeFilter,
	download,
	type LoadView,
	useLoad,
	useLoadChanges,
	useLoadRefusals,
	useUndoPreview,
} from "./queries";
import { UndoDialog } from "./UndoDialog";
import { reasonOf, STEPS, sized, toolsOf, VERB, WROTE } from "./words";

const ICONS: Record<LoadView["how"], typeof Upload> = {
	upload: Upload,
	connection: Database,
	fix: Pencil,
	add: Pencil,
	merge: GitMerge,
	undo: Undo2,
};

/** A change's kind as the Changes table says it. */
const KINDS: Record<string, string> = {
	created: "new",
	updated: "updated",
	removed: "removed",
	restored: "restored",
};

function Panel({ title, children }: { title: string; children: ReactNode }) {
	return (
		<section className="flex flex-col gap-2 border px-3.5 py-3">
			<h2 className="font-semibold text-muted-foreground text-xs tracking-wider">
				{title}
			</h2>
			{children}
		</section>
	);
}

function Tiles({ load, kept }: { load: LoadView; kept?: number }) {
	if (load.how === "merge")
		return (
			<MetricGrid columns={4}>
				<MetricTile
					label="Records merged"
					value={load.merged.toLocaleString()}
					caption="removed into the survivor"
				/>
				<MetricTile
					label="Values changed"
					value={load.values_changed.toLocaleString()}
					caption="on the survivor"
				/>
				<MetricTile
					label="Edges moved"
					value={load.edges_moved.toLocaleString()}
				/>
				<MetricTile
					label="Edges dropped"
					value={load.edges_dropped.toLocaleString()}
					caption="the survivor had them, or a self-loop"
				/>
			</MetricGrid>
		);
	if (load.how === "undo")
		return (
			<MetricGrid columns={4}>
				<MetricTile
					label="Records removed"
					value={load.removed.toLocaleString()}
				/>
				<MetricTile
					label="Made again"
					value={load.created.toLocaleString()}
					caption="records and edges a merge removed"
				/>
				<MetricTile
					label="Values restored"
					value={load.restored.toLocaleString()}
				/>
				<MetricTile
					label="Kept"
					value={load.kept.toLocaleString()}
					caption="changed since, left as they are"
				/>
			</MetricGrid>
		);
	return (
		<MetricGrid columns={5}>
			<MetricTile
				label={load.how === "upload" ? "Rows in the file" : "Rows read"}
				value={load.rows?.toLocaleString() ?? "—"}
				caption={[
					load.file_format?.toUpperCase(),
					load.file_bytes === null ? null : sized(load.file_bytes),
					counted(load.columns.length, "column"),
				]
					.filter(Boolean)
					.join(" · ")}
			/>
			<MetricTile
				label="Written"
				value={load.written.toLocaleString()}
				caption={`${load.created.toLocaleString()} new · ${load.updated.toLocaleString()} updated`}
			/>
			<MetricTile
				label="Values changed"
				value={load.values_changed.toLocaleString()}
				caption={`on ${counted(load.updated, "record")}`}
			/>
			<MetricTile
				label="Refused"
				value={load.refused.toLocaleString()}
				caption="kept out, a reason each"
				tone={load.refused ? "warning" : undefined}
				flagged={load.refused > 0}
			/>
			<MetricTile
				label="Changed since"
				value={kept === undefined ? "—" : kept.toLocaleString()}
				caption="values a later write changed"
			/>
		</MetricGrid>
	);
}

/** Previous and Next over a list read a page at a time. */
function Pager({
	back,
	next,
	onBack,
	onNext,
}: {
	back: boolean;
	next: boolean;
	onBack: () => void;
	onNext: () => void;
}) {
	return (
		<>
			<Button size="sm" variant="outline" disabled={!back} onClick={onBack}>
				<ChevronLeft /> Previous
			</Button>
			<Button size="sm" variant="outline" disabled={!next} onClick={onNext}>
				Next <ChevronRight />
			</Button>
		</>
	);
}

function Changes({ graph, load }: { graph: string; load: LoadView }) {
	// Each page read: the cursor it was read from, and the place of its first row.
	const [pages, setPages] = useState<{ after: number; first: number }[]>([]);
	const [filter, setFilter] = useState<ChangeFilter>({});
	const asked = useDeferredValue(filter);
	const page = useLoadChanges(graph, load.id, pages.at(-1)?.after, asked);
	const narrowed = !!(filter.q || filter.kind || filter.property);
	// A new filter reads from the first page again.
	const narrow = (next: ChangeFilter) => {
		setFilter({ ...filter, ...next });
		setPages([]);
	};
	if (page.isError)
		return (
			<ErrorAlert error={page.error} onRetry={() => void page.refetch()} />
		);
	if (!page.data) return <Loading />;
	const rows = page.data.changes;
	if (rows.length === 0 && pages.length === 0 && !narrowed)
		return (
			<p className="text-muted-foreground">This load changed no values.</p>
		);
	const first = (pages.at(-1)?.first ?? 0) + 1;
	const ofSource = load.how !== "merge" && load.how !== "undo";
	const properties = [
		...Object.values(load.mapping.columns),
		...Object.keys(load.mapping.points),
	]
		.filter((p): p is string => !!p)
		.sort();
	return (
		<section aria-label="Changes" className="flex flex-col gap-2">
			<div className="flex flex-wrap items-center gap-2">
				<div className="w-72">
					<SearchInput
						inputSize="sm"
						aria-label="Find a record by key"
						placeholder="Find a record by key"
						value={filter.q ?? ""}
						onChange={(q) => narrow({ q })}
						clearable
					/>
				</div>
				<MultiFilterChip
					label="Change"
					allLabel="any"
					multiple={false}
					options={Object.entries(KINDS).map(([value, label]) => ({
						value,
						label,
					}))}
					value={filter.kind ? [filter.kind] : []}
					onChange={(v) =>
						narrow({ kind: (v[0] || undefined) as ChangeFilter["kind"] })
					}
				/>
				{properties.length > 0 && (
					<MultiFilterChip
						label="Property"
						allLabel="any"
						multiple={false}
						options={[...new Set(properties)]}
						value={filter.property ? [filter.property] : []}
						onChange={(v) => narrow({ property: v[0] || undefined })}
					/>
				)}
			</div>
			{rows.length === 0 ? (
				<p className="text-muted-foreground">No change matches.</p>
			) : (
				<Table>
					<TableHeader>
						<TableRow>
							<TableHead>Record</TableHead>
							<TableHead>Change</TableHead>
							<TableHead>Property</TableHead>
							<TableHead>Before</TableHead>
							<TableHead>After</TableHead>
							<TableHead>Since</TableHead>
						</TableRow>
					</TableHeader>
					<TableBody>
						{rows.map((c) => (
							<TableRow key={c.id}>
								<TableCell className="font-mono font-semibold">
									{c.record_key}
								</TableCell>
								<TableCell>
									<Badge
										tone={c.kind === "created" ? "success" : "info"}
										variant="soft"
										size="xs"
									>
										{KINDS[c.kind] ?? c.kind}
									</Badge>
								</TableCell>
								<TableCell>{c.property}</TableCell>
								<TableCell className="font-mono text-muted-foreground">
									{shown(c.before)}
								</TableCell>
								<TableCell className="font-mono">{shown(c.after)}</TableCell>
								<TableCell className="text-sm">
									{c.since ? (
										<Link
											className="text-warning"
											to={modelPaths.load(graph, c.since.id)}
										>
											{WROTE[c.since.how]} · {when(c.since.at)}
										</Link>
									) : (
										<span className="text-muted-foreground">—</span>
									)}
								</TableCell>
							</TableRow>
						))}
					</TableBody>
				</Table>
			)}
			<div className="flex items-center gap-2">
				{rows.length > 0 && (
					<span className="text-muted-foreground text-sm">
						{first.toLocaleString()}–
						{(first + rows.length - 1).toLocaleString()}
						{/* The engine counts the whole load, not a narrowed list. */}
						{!narrowed && ` of ${counted(load.changes, "change")}`}
						{!narrowed &&
							ofSource &&
							` (${counted(load.created, "new record")}, ${counted(load.values_changed, "value")})`}
					</span>
				)}
				<span className="grow" />
				<Pager
					back={pages.length > 0}
					next={!!page.data.next}
					onBack={() => setPages(pages.slice(0, -1))}
					onNext={() =>
						page.data?.next &&
						setPages([
							...pages,
							{ after: page.data.next, first: first - 1 + rows.length },
						])
					}
				/>
			</div>
		</section>
	);
}

function Refused({ graph, load }: { graph: string; load: LoadView }) {
	const [after, setAfter] = useState<number[]>([]);
	const page = useLoadRefusals(graph, load.id, after.at(-1));
	if (page.isError)
		return (
			<ErrorAlert error={page.error} onRetry={() => void page.refetch()} />
		);
	if (!page.data) return <Loading />;
	if (page.data.refusals.length === 0 && after.length === 0)
		return <p className="text-muted-foreground">No row was refused.</p>;
	return (
		<section aria-label="Refused" className="flex flex-col gap-2">
			<Table>
				<TableHeader>
					<TableRow>
						<TableHead>Row</TableHead>
						<TableHead>Record</TableHead>
						<TableHead>Why it is refused</TableHead>
					</TableRow>
				</TableHeader>
				<TableBody>
					{page.data.refusals.map((r) => (
						<TableRow key={r.id}>
							<TableCell className="font-mono text-muted-foreground">
								{r.row.toLocaleString()}
							</TableCell>
							<TableCell className="font-mono">{r.record_key ?? "—"}</TableCell>
							<TableCell>{r.message}</TableCell>
						</TableRow>
					))}
				</TableBody>
			</Table>
			<div className="flex justify-end gap-2">
				<Pager
					back={after.length > 0}
					next={!!page.data.next}
					onBack={() => setAfter(after.slice(0, -1))}
					onNext={() => page.data?.next && setAfter([...after, page.data.next])}
				/>
			</div>
		</section>
	);
}

function Columns({ load }: { load: LoadView }) {
	const fed = new Map<string, string | null>(
		Object.entries(load.mapping.columns),
	);
	for (const [prop, [lat, lon]] of Object.entries(load.mapping.points)) {
		fed.set(lat, `${prop} (lat)`);
		fed.set(lon, `${prop} (lon)`);
	}
	if (load.mapping.source) fed.set(load.mapping.source, "the source's key");
	if (load.mapping.target) fed.set(load.mapping.target, "the target's key");
	return (
		<Table>
			<TableHeader>
				<TableRow>
					<TableHead>Column</TableHead>
					<TableHead>Loaded into</TableHead>
				</TableRow>
			</TableHeader>
			<TableBody>
				{load.columns.map((c) => (
					<TableRow key={c}>
						<TableCell className="font-mono">{c}</TableCell>
						<TableCell className={fed.get(c) ? "" : "text-muted-foreground"}>
							{fed.get(c) ?? "Not loaded"}
						</TableCell>
					</TableRow>
				))}
			</TableBody>
		</Table>
	);
}

/** When a load ran, mid-sentence: `today 10:01 → 10:02, 14 s`, the end a clock time on the same day, the length from the engine's start and finish. */
function ranAt(load: LoadView): string {
	const start = load.started_at ?? load.created_at;
	const end = load.finished_at;
	if (!end) return whenLower(start);
	const sameDay =
		new Date(start).toDateString() === new Date(end).toDateString();
	const length = load.started_at
		? `, ${took(new Date(end).getTime() - new Date(load.started_at).getTime())}`
		: "";
	return `${whenLower(start)} → ${sameDay ? clock(end) : whenLower(end)}${length}`;
}

export function LoadPage() {
	const { graph = "", id = "" } = useParams();
	const query = useLoad(graph, id);
	const load = query.data;
	const undoable =
		!!load &&
		load.how !== "undo" &&
		["written", "partly", "failed"].includes(load.state);
	const would = useUndoPreview(graph, id, undoable);
	const [asking, setAsking] = useState(false);
	const version = useModel(graph, load?.model ?? "").data?.active_version;
	const shape = [
		...(version?.node_types ?? []),
		...(version?.edge_types ?? []),
	].find((t) => t.name === load?.type);
	// The property its rows matched records by, from the version the load wrote with.
	const key = load?.match_key ?? undefined;
	const rangeOf = (name: string) =>
		shape?.properties.find((p) => p.name === name)?.range;
	const connection = useGraph(graph).data?.connection_name;
	useCrumbName(id, load?.source);
	usePageStatus(
		load
			? `Load ${load.source} · ${load.written.toLocaleString()} written · ${load.refused.toLocaleString()} refused`
			: null,
	);

	if (query.isError)
		return isNotFound(query.error) ? (
			<NotFound
				thing="Load"
				backTo={modelPaths.loads(graph)}
				backLabel="Loads"
			/>
		) : (
			<div className="p-6">
				<ErrorAlert error={query.error} onRetry={() => void query.refetch()} />
			</div>
		);
	if (!load) return <Loading />;
	const Icon = ICONS[load.how];
	const tools = toolsOf(load);
	const fromSource = FROM_A_SOURCE.has(load.how);

	return (
		<div className="flex h-full flex-col gap-3 overflow-auto p-6">
			<PageTitle
				title={
					<span className="flex items-center gap-2.5">
						<Icon aria-hidden className="size-4 text-muted-foreground" />
						<span className="font-mono">{load.source}</span>
					</span>
				}
				badges={<LoadStateBadge load={load} />}
				lead={
					<>
						{VERB[load.how]}{" "}
						<Link
							className={linkVariants()}
							to={modelPaths.model(graph, load.model)}
						>
							{load.model}
						</Link>
						{" › "}
						<Link
							className={linkVariants()}
							to={modelPaths.records(graph, load.model, load.type)}
						>
							{load.type}
						</Link>{" "}
						by {load.by_name ?? load.by ?? "someone"} · {ranAt(load)}
						{key && load.how !== "undo" ? ` · matched by ${key}` : ""}
						{tools
							? ` · through ${tools}${connection ? ` on ${connection}` : ""}`
							: ""}
						{load.undo_of && (
							<>
								{" · "}
								<Link to={modelPaths.load(graph, load.undo_of)}>
									the load it undid
								</Link>
							</>
						)}
					</>
				}
				actions={
					<>
						{load.file_format && (
							<Button
								size="sm"
								variant="ghost"
								onClick={() => void download(graph, id, "file", load.source)}
							>
								<Download /> The file
							</Button>
						)}
						{load.refused > 0 && fromSource && (
							<Button
								size="sm"
								variant="outline"
								onClick={() =>
									void download(
										graph,
										id,
										"refusals.csv",
										`${load.source}-refused.csv`,
									)
								}
							>
								<Download /> Refused rows
							</Button>
						)}
						{undoable && (
							<Button
								size="sm"
								variant="outline"
								onClick={() => setAsking(true)}
							>
								Undo load
							</Button>
						)}
					</>
				}
			/>

			{load.note && (
				<p className="text-muted-foreground">
					<span className="font-semibold text-foreground">Why: </span>
					{load.note}
				</p>
			)}
			<LoadWarnings warnings={load.warnings} />
			{load.error && (
				<p role="alert" className="text-destructive">
					Stopped: {load.error}. What it wrote before is logged, and Undo can
					remove it.
				</p>
			)}
			<Tiles load={load} kept={would.data?.kept} />

			<Tabs variant="underline" defaultValue="changes" className="gap-4">
				<div className="flex flex-wrap items-center gap-2">
					<TabsList>
						<TabsTrigger value="changes">
							Changes · {load.changes.toLocaleString()}
						</TabsTrigger>
						<TabsTrigger value="refused">
							Refused · {load.refused.toLocaleString()}
						</TabsTrigger>
						<TabsTrigger value="columns">
							Columns
							{load.columns.length
								? ` · ${load.columns_mapped.toLocaleString()} of ${load.columns.length.toLocaleString()}`
								: ""}
						</TabsTrigger>
					</TabsList>
					<span className="grow" />
					{fromSource && load.unchanged > 0 && (
						<span className="text-muted-foreground text-sm">
							{counted(load.unchanged, "record")} already held these values and
							were left as they were
						</span>
					)}
				</div>

				<div className="grid items-start gap-5 @wide/main:grid-cols-[minmax(0,1fr)_380px]">
					<div className="min-w-0">
						<TabsContent value="changes">
							<Changes graph={graph} load={load} />
						</TabsContent>
						<TabsContent value="refused">
							<Refused graph={graph} load={load} />
						</TabsContent>
						<TabsContent value="columns">
							<Columns load={load} />
						</TabsContent>
					</div>

					<aside aria-label="About this load" className="flex flex-col gap-4">
						{load.refused > 0 && (
							<Panel title={`REFUSED · ${load.refused.toLocaleString()}`}>
								{load.refused_by.map((r) => (
									<div
										key={`${r.code}:${r.property ?? ""}`}
										className="flex items-center gap-2"
									>
										<StatusDot tone="warning" size="xs" />
										<span className="grow">{reasonOf(r, rangeOf, key)}</span>
										<span className="text-muted-foreground text-sm">
											{counted(r.rows, "row")}
										</span>
									</div>
								))}
								<span className="text-muted-foreground text-sm">
									{load.how === "upload"
										? `Fix them in the file and upload it again; rows already written match by ${key ?? "their key"} and are left alone.`
										: load.how === "connection"
											? `Fix them in the source and load it again; rows already written match by ${key ?? "their key"} and are left alone.`
											: "Type them again; what was written is left as it is."}
								</span>
							</Panel>
						)}
						{would.data && (
							<Panel title="IF YOU UNDO IT">
								<span>
									{counted(would.data.removed, "new record")}{" "}
									{would.data.removed === 1 ? "is" : "are"} removed
									{would.data.edges_removed > 0
										? `, with ${would.data.removed === 1 ? "its" : "their"} edges`
										: ""}
									.
								</span>
								<span>
									{counted(would.data.restored, "value")}{" "}
									{would.data.restored === 1 ? "goes" : "go"} back to what{" "}
									{would.data.restored === 1 ? "it was" : "they were"}
									{load.started_at ? ` before ${clock(load.started_at)}` : ""}.
								</span>
								{would.data.kept > 0 && (
									<span className="text-warning">
										{counted(would.data.kept, "value")} changed since; they keep
										the later value.
									</span>
								)}
								<span className="text-muted-foreground text-sm">
									Undo is a write of its own, recorded under this load.
								</span>
							</Panel>
						)}
						<Panel title="STEPS">
							{load.steps.map((s) => (
								<div
									key={`${s.step}:${s.at}`}
									className="flex items-center gap-2"
								>
									<StatusDot tone="success" size="xs" />
									<span className="grow">
										{STEPS[String(s.step)] ?? String(s.step)}
										{s.detail ? ` · ${String(s.detail)}` : ""}
									</span>
									<span className="font-mono text-muted-foreground text-sm">
										{clock(String(s.at), true)}
									</span>
								</div>
							))}
						</Panel>
					</aside>
				</div>
			</Tabs>

			<UndoDialog
				graph={graph}
				load={asking ? load : null}
				onClose={() => setAsking(false)}
			/>
		</div>
	);
}
