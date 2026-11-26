/**
 * One load: what it read and wrote, by whom and when; its tiles (every number
 * the engine's); its Changes, Refused rows and Columns; what Undo would do,
 * read against the graph now; and its steps. It polls while the load runs.
 * The file and the refused rows download through the signed-in client; Undo
 * load asks first, then opens the undo load.
 */
import {
	AlertDialog,
	AlertDialogAction,
	AlertDialogCancel,
	AlertDialogContent,
	AlertDialogDescription,
	AlertDialogFooter,
	AlertDialogHeader,
	AlertDialogTitle,
	Badge,
	Button,
	MetricGrid,
	MetricTile,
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
import { problemMessage } from "@invana-studio/api-client";
import { useRole } from "@invana-studio/auth";
import { ChevronRight, Download } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { PageTitle } from "@/app/PageTitle";
import { askA, ErrorAlert, Loading, NotFound } from "@/app/states";
import { isNotFound } from "@/model/isNotFound";
import { modelPaths } from "@/model/paths";
import { shown, when } from "./format";
import { FROM_A_SOURCE, LoadStateText } from "./LoadsPage";
import {
	download,
	type LoadView,
	useLoad,
	useLoadChanges,
	useLoadRefusals,
	useUndo,
	useUndoPreview,
} from "./queries";

const CODES: Record<string, string> = {
	"row.no_key": "the key is empty",
	"row.repeated_key": "the key is on an earlier row",
	"value.required": "a required value is empty",
	"value.range": "a value does not read as its range",
	"value.enum": "a value is not one of its values",
	"value.min": "a value is below its minimum",
	"value.max": "a value is above its maximum",
	"value.unique": "a unique value is held by another record",
	"edge.no_endpoint": "an end names no record",
	"row.no_record": "no record has the key",
	"row.key_held": "a record holds the key already",
	"row.key_fixed": "the key would change",
	"value.changed_since": "a value changed since it was shown",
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
				label="Rows read"
				value={load.rows?.toLocaleString() ?? "—"}
				caption={
					load.file_format
						? `${load.file_format.toUpperCase()} · ${load.columns.length} columns`
						: `${load.columns.length} columns`
				}
			/>
			<MetricTile
				label="Written"
				value={load.written.toLocaleString()}
				caption={`${load.created.toLocaleString()} new · ${load.updated.toLocaleString()} updated`}
			/>
			<MetricTile
				label="Values changed"
				value={load.values_changed.toLocaleString()}
				caption={`${load.unchanged.toLocaleString()} rows already held them`}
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

function Changes({ graph, load }: { graph: string; load: LoadView }) {
	const [after, setAfter] = useState<number[]>([]);
	const page = useLoadChanges(graph, load.id, after.at(-1));
	if (page.isError)
		return (
			<ErrorAlert error={page.error} onRetry={() => void page.refetch()} />
		);
	if (!page.data) return <Loading />;
	return (
		<div className="flex flex-col gap-2">
			<div className="border">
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
						{page.data.changes.map((c) => (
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
										{c.kind}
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
											{c.since.source} · {when(c.since.at)}
										</Link>
									) : (
										<span className="text-muted-foreground">—</span>
									)}
								</TableCell>
							</TableRow>
						))}
					</TableBody>
				</Table>
			</div>
			<div className="flex justify-end gap-2">
				<Button
					size="sm"
					variant="outline"
					disabled={!after.length}
					onClick={() => setAfter(after.slice(0, -1))}
				>
					Previous
				</Button>
				<Button
					size="sm"
					variant="outline"
					disabled={!page.data.next}
					onClick={() =>
						page.data?.next && setAfter([...after, page.data.next])
					}
				>
					Next <ChevronRight />
				</Button>
			</div>
		</div>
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
	return (
		<div className="flex flex-col gap-2">
			<div className="border">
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
								<TableCell className="font-mono">
									{r.record_key ?? "—"}
								</TableCell>
								<TableCell>{r.message}</TableCell>
							</TableRow>
						))}
					</TableBody>
				</Table>
			</div>
			<div className="flex justify-end gap-2">
				<Button
					size="sm"
					variant="outline"
					disabled={!after.length}
					onClick={() => setAfter(after.slice(0, -1))}
				>
					Previous
				</Button>
				<Button
					size="sm"
					variant="outline"
					disabled={!page.data.next}
					onClick={() =>
						page.data?.next && setAfter([...after, page.data.next])
					}
				>
					Next <ChevronRight />
				</Button>
			</div>
		</div>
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
		<div className="border">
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
		</div>
	);
}

export function LoadPage() {
	const { graph = "", id = "" } = useParams();
	const navigate = useNavigate();
	const { canModel } = useRole();
	const query = useLoad(graph, id);
	const load = query.data;
	const undoable =
		!!load &&
		load.how !== "undo" &&
		["written", "partly", "failed"].includes(load.state);
	const would = useUndoPreview(graph, id, undoable && canModel);
	const undo = useUndo(graph);
	const [asking, setAsking] = useState(false);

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

	return (
		<div className="flex h-full flex-col gap-3 overflow-auto p-6">
			<PageTitle
				title={
					<span className="flex items-center gap-2.5">
						<span className="font-mono">{load.source}</span>
						<span className="font-normal text-base">
							<LoadStateText load={load} />
						</span>
					</span>
				}
				lead={
					<>
						{load.how === "undo" ? "Undid a load of " : "Into "}
						<Link to={modelPaths.records(graph, load.model, load.type)}>
							{load.model} › {load.type}
						</Link>{" "}
						v{load.version} by {load.by ?? "someone"} ·{" "}
						{when(load.started_at ?? load.created_at)}
						{load.finished_at ? ` → ${when(load.finished_at)}` : ""}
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
						{load.refused > 0 && FROM_A_SOURCE.has(load.how) && (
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
								className="text-destructive"
								disabled={!canModel}
								title={
									canModel ? undefined : String(askA("modeller", "undo it"))
								}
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
			{load.error && (
				<p role="alert" className="text-destructive">
					Stopped: {load.error}. What it wrote before is logged, and Undo can
					remove it.
				</p>
			)}
			<Tiles load={load} kept={would.data?.kept} />

			<div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_380px]">
				<Tabs defaultValue="changes">
					<TabsList>
						<TabsTrigger value="changes">
							Changes · {load.changes.toLocaleString()}
						</TabsTrigger>
						<TabsTrigger value="refused">
							Refused · {load.refused.toLocaleString()}
						</TabsTrigger>
						<TabsTrigger value="columns">Columns</TabsTrigger>
					</TabsList>
					<TabsContent value="changes">
						<Changes graph={graph} load={load} />
					</TabsContent>
					<TabsContent value="refused">
						<Refused graph={graph} load={load} />
					</TabsContent>
					<TabsContent value="columns">
						<Columns load={load} />
					</TabsContent>
				</Tabs>

				<aside className="flex flex-col gap-4">
					{load.refused > 0 && (
						<Panel title={`REFUSED · ${load.refused.toLocaleString()}`}>
							{Object.entries(load.refused_by_code).map(([code, rows]) => (
								<div key={code} className="flex items-center gap-2">
									<StatusDot tone="warning" size="xs" />
									<span className="grow">{CODES[code] ?? code}</span>
									<span className="text-muted-foreground text-sm">
										{rows.toLocaleString()} rows
									</span>
								</div>
							))}
							<span className="text-muted-foreground text-sm">
								{FROM_A_SOURCE.has(load.how)
									? "Fix them in the file and load it again; rows already written match by their key and are left alone."
									: "Type them again; what was written is left as it is."}
							</span>
						</Panel>
					)}
					{would.data && (
						<Panel title="IF YOU UNDO IT">
							<span>
								{would.data.removed.toLocaleString()} new records are removed,
								with {would.data.edges_removed.toLocaleString()} edges.
							</span>
							<span>
								{would.data.restored.toLocaleString()} values go back to what
								they were.
							</span>
							{would.data.kept > 0 && (
								<span className="text-warning">
									{would.data.kept.toLocaleString()} values were changed since;
									they keep the later value.
								</span>
							)}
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
									{String(s.step)} · {String(s.detail)}
								</span>
								<span className="font-mono text-muted-foreground text-sm">
									{new Date(String(s.at)).toLocaleTimeString()}
								</span>
							</div>
						))}
					</Panel>
				</aside>
			</div>

			<AlertDialog open={asking} onOpenChange={setAsking}>
				<AlertDialogContent>
					<AlertDialogHeader>
						<AlertDialogTitle>Undo {load.source}?</AlertDialogTitle>
						<AlertDialogDescription>
							{would.data
								? `${would.data.removed} records are removed and ${would.data.restored} values put back; ${would.data.kept} changed since are kept.`
								: "What it wrote is removed or put back, unless it changed since."}{" "}
							The undo is a load of its own, and cannot itself be undone.
						</AlertDialogDescription>
					</AlertDialogHeader>
					{undo.error && (
						<p role="alert" className="text-destructive text-sm">
							{problemMessage(undo.error)}
						</p>
					)}
					<AlertDialogFooter>
						<AlertDialogCancel>Keep it</AlertDialogCancel>
						<AlertDialogAction
							disabled={undo.isPending}
							onClick={(event) => {
								event.preventDefault();
								undo.mutate(load.id, {
									onSuccess: (undoing) => {
										setAsking(false);
										navigate(modelPaths.load(graph, undoing.id));
									},
								});
							}}
						>
							Undo load
						</AlertDialogAction>
					</AlertDialogFooter>
				</AlertDialogContent>
			</AlertDialog>
		</div>
	);
}
