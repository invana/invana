/**
 * Every load into the Graph's models, newest first: the tiles for the last
 * seven days (the engine's summary), the loads filtered by the model they wrote
 * into or their state (the tree column sets both), and per row its counts, its
 * state and Refused rows. Upload opens Upload (a file or a connection's dataset); Add by hand opens its
 * forms.
 */
import {
	Badge,
	Button,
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
import { ChevronRight, Download, Pencil, Upload } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { count, PageTitle } from "@/app/PageTitle";
import { ErrorAlert, Loading } from "@/app/states";
import { ActivityGrid, dayName } from "@/model/ActivityGrid";
import { modelPaths } from "@/model/paths";
import { useActivity } from "@/model/queries";
import { BringInDialog, DATA_FILES } from "@/model/WaysIn";
import { AddDialog } from "./AddDialog";
import { when } from "./format";
import {
	download,
	type LoadState,
	type LoadView,
	useLoadCounts,
	useLoads,
	useLoadsSummary,
} from "./queries";
import { STATES } from "./tree";
import { UploadDialog } from "./UploadDialog";

const HOW: Record<LoadView["how"], string> = {
	upload: "Upload",
	connection: "From a connection",
	fix: "Fixed by hand",
	add: "Added by hand",
	merge: "Merge",
	undo: "Undo",
};

/** Loads that read rows from a file or a dataset, so their refused rows download as CSV. */
export const FROM_A_SOURCE = new Set<LoadView["how"]>(["upload", "connection"]);

/** A load's state as a dot and its words, with progress while it runs. */
export function LoadStateText({ load }: { load: LoadView }) {
	const state = STATES[load.state];
	const progress =
		load.state === "running" && load.rows
			? ` · ${Math.min(100, Math.round((100 * load.progress) / load.rows))}%`
			: "";
	return (
		<span className="inline-flex items-center gap-1.5">
			<StatusDot tone={state.tone} size="xs" />
			{state.label}
			{progress}
		</span>
	);
}

export function LoadsPage() {
	const { graph = "" } = useParams();
	const [search, setSearch] = useSearchParams();
	const model = search.get("model") ?? undefined;
	const state = (search.get("state") as LoadState | null) ?? undefined;
	const [after, setAfter] = useState<string[]>([]);
	// `?open=upload`, `?open=dataset` or `?open=add`: Bring in what you have opens Upload (on a file or a
	// connection's dataset) or Add by hand here.
	const opening = search.get("open");
	const [uploading, setUploadingState] = useState(
		opening === "upload" || opening === "dataset",
	);
	const [adding, setAddingState] = useState(opening === "add");
	const [bringing, setBringing] = useState(false);
	const closed = (set: (open: boolean) => void) => (open: boolean) => {
		set(open);
		if (!open && search.has("open"))
			setSearch(
				(now) => {
					now.delete("open");
					return now;
				},
				{ replace: true },
			);
	};
	const setUploading = closed(setUploadingState);
	const setAdding = closed(setAddingState);
	// Bring in what you have may be opened from Loads itself, so the page follows `?open=` while mounted.
	useEffect(() => {
		if (opening === "upload" || opening === "dataset") setUploadingState(true);
		if (opening === "add") setAddingState(true);
	}, [opening]);
	const loads = useLoads(graph, { model, state, after: after.at(-1) });
	const summary = useLoadsSummary(graph).data;
	const activity = useActivity(graph, 371, model).data;
	const counts = useLoadCounts(graph).data;
	// The engine's count of the loads shown: all of them, or those of the model or state picked.
	const total = model
		? counts?.by_model[model]
		: state
			? counts?.by_state[state]
			: counts?.total;

	return (
		<div className="flex h-full flex-col gap-4 overflow-auto p-6">
			<PageTitle
				title="Loads"
				lead={[
					total === undefined ? null : `${count(total, "load")} in ${graph}`,
					"Every write of data into a model, newest first. A load never deletes; Undo removes what it wrote.",
				]
					.filter(Boolean)
					.join(" · ")}
				actions={
					<>
						<Button size="sm" variant="outline" onClick={() => setAdding(true)}>
							<Pencil /> Add by hand
						</Button>
						<Button size="sm" onClick={() => setUploading(true)}>
							<Upload /> Upload
						</Button>
					</>
				}
			/>
			{activity && (
				<ActivityGrid
					title="Records written per day"
					summary={[
						"the last 53 weeks",
						`${activity.totals.rows_refused.toLocaleString()} rows refused on ${count(activity.totals.rows_refused_days, "day")}`,
					].join(" · ")}
					days={activity.days}
					value={(d) => d.records_written}
					marked={(d) => d.rows_refused > 0}
					label={(d) =>
						[
							dayName(d.day),
							count(d.records_written, "record"),
							...(d.rows_refused
								? [`${d.rows_refused.toLocaleString()} rows refused`]
								: []),
						].join(" · ")
					}
				/>
			)}
			{summary && (
				<MetricGrid columns={4}>
					<MetricTile
						label="Loads"
						value={summary.loads.toLocaleString()}
						caption="the last seven days"
					/>
					<MetricTile
						label="Running"
						value={summary.running.toLocaleString()}
						tone={summary.running ? "running" : undefined}
					/>
					<MetricTile
						label="Records written"
						value={summary.records_written.toLocaleString()}
						caption="created or updated"
					/>
					<MetricTile
						label="Rows refused"
						value={summary.rows_refused.toLocaleString()}
						caption={`in ${summary.loads_with_refusals} loads`}
						tone={summary.rows_refused ? "warning" : undefined}
						flagged={summary.rows_refused > 0}
					/>
				</MetricGrid>
			)}
			{(model || state) && (
				<div className="flex items-center gap-2">
					{model && <Badge variant="outline">Into {model}</Badge>}
					{state && <Badge variant="outline">{STATES[state].label}</Badge>}
					<Link className="text-sm" to={modelPaths.loads(graph)}>
						All loads
					</Link>
				</div>
			)}
			{loads.isPending && <Loading />}
			{loads.isError && (
				<ErrorAlert error={loads.error} onRetry={() => void loads.refetch()} />
			)}
			{loads.data?.loads.length === 0 && (
				<EmptyState
					title="No loads yet"
					description={`Upload a file (${DATA_FILES}) into a published type, load a connection's dataset (a SQL table or view, a file in S3), or type records by hand. Each load shows here and can be undone.`}
					actions={
						<>
							<Button size="sm" onClick={() => setUploading(true)}>
								<Upload /> Upload
							</Button>
							<Button
								size="sm"
								variant="ghost"
								onClick={() => setBringing(true)}
							>
								Bring in what you have
							</Button>
						</>
					}
				/>
			)}
			{loads.data && loads.data.loads.length > 0 && (
				<div className="border">
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>When</TableHead>
								<TableHead>File or source</TableHead>
								<TableHead>Into</TableHead>
								<TableHead>How</TableHead>
								<TableHead>By</TableHead>
								<TableHead className="text-right">Written</TableHead>
								<TableHead className="text-right">Refused</TableHead>
								<TableHead>State</TableHead>
								<TableHead />
							</TableRow>
						</TableHeader>
						<TableBody>
							{loads.data.loads.map((l) => (
								<TableRow key={l.id}>
									<TableCell className="text-muted-foreground text-sm">
										{when(l.created_at)}
									</TableCell>
									<TableCell>
										<Link
											className="font-mono"
											to={modelPaths.load(graph, l.id)}
										>
											{l.source}
										</Link>
									</TableCell>
									<TableCell>
										{l.model} › {l.type}
									</TableCell>
									<TableCell className="text-muted-foreground">
										{HOW[l.how]}
									</TableCell>
									<TableCell>{l.by ?? "—"}</TableCell>
									<TableCell className="text-right">
										{l.how === "undo"
											? l.removed.toLocaleString()
											: l.written.toLocaleString()}
									</TableCell>
									<TableCell
										className={`text-right ${l.refused ? "text-warning" : "text-muted-foreground"}`}
									>
										{l.refused.toLocaleString()}
									</TableCell>
									<TableCell>
										<LoadStateText load={l} />
									</TableCell>
									<TableCell className="text-right">
										{l.refused > 0 && FROM_A_SOURCE.has(l.how) && (
											<Button
												size="xs"
												variant="ghost"
												onClick={() =>
													void download(
														graph,
														l.id,
														"refusals.csv",
														`${l.source}-refused.csv`,
													)
												}
											>
												<Download /> Refused rows
											</Button>
										)}
									</TableCell>
								</TableRow>
							))}
						</TableBody>
					</Table>
				</div>
			)}
			{loads.data && (after.length > 0 || loads.data.next) && (
				<div className="flex justify-end gap-2">
					<Button
						size="sm"
						variant="outline"
						disabled={!after.length}
						onClick={() => setAfter(after.slice(0, -1))}
					>
						Newer
					</Button>
					<Button
						size="sm"
						variant="outline"
						disabled={!loads.data.next}
						onClick={() =>
							loads.data?.next && setAfter([...after, loads.data.next])
						}
					>
						Older <ChevronRight />
					</Button>
				</div>
			)}
			{uploading && (
				<UploadDialog
					graph={graph}
					from={opening === "dataset" ? "dataset" : "file"}
					onClose={() => setUploading(false)}
				/>
			)}
			{adding && <AddDialog graph={graph} onClose={() => setAdding(false)} />}
			<BringInDialog graph={graph} open={bringing} onOpenChange={setBringing} />
		</div>
	);
}
