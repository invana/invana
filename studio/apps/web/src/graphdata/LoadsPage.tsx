/**
 * Every load into the Graph's models, newest first, as canvas board *Loads*
 * (`loads`) draws it: a year of records written, the month's tiles (the
 * engine's summary since the first of the month), a search and the Into, By
 * and State filters (the tree sets Into and State, in the URL), and per row its counts,
 * its state, Undo load and Refused rows. Upload a file opens Upload (a file or
 * a connection's dataset); Add by hand opens its forms.
 */

import { dataVar } from "@invana/styling/color";
import {
	Badge,
	Button,
	EmptyState,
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
} from "@invana/ui";
import { useAuth } from "@invana-studio/auth";
import { ChevronRight, Pencil, Upload } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { clock } from "@/app/ago";
import { PageTitle } from "@/app/PageTitle";
import { usePageStatus } from "@/app/StatusBar";
import { ErrorAlert, Loading } from "@/app/states";
import { ActivityGrid, dayName } from "@/model/ActivityGrid";
import { useHues } from "@/model/hues";
import { modelPaths } from "@/model/paths";
import { useActivity } from "@/model/queries";
import { AddDialog } from "./AddDialog";
import { counted, when } from "./format";
import {
	download,
	type LoadState,
	type LoadView,
	useLoadCounts,
	useLoads,
	useLoadsSummary,
} from "./queries";
import { STATES } from "./tree";
import { UndoDialog } from "./UndoDialog";
import { UploadDialog } from "./UploadDialog";
import { HOW } from "./words";

/** Loads that read rows from a file or a dataset, so their refused rows download as CSV. */
export const FROM_A_SOURCE = new Set<LoadView["how"]>(["upload", "connection"]);

/** The loads Undo is offered for from a row: those that wrote, all or part. */
const UNDOABLE = new Set<LoadState>(["written", "partly"]);

const BADGE_TONES = {
	muted: "muted",
	queued: "muted",
	info: "info",
	running: "info",
	success: "success",
	warning: "warning",
	error: "destructive",
} as const;

/** The progress of a running load: ` · 61%`. */
function progressOf(load: LoadView): string {
	return load.state === "running" && load.rows
		? ` · ${Math.min(100, Math.round((100 * load.progress) / load.rows))}%`
		: "";
}

/** A load's state as a dot and its words, with progress while it runs. */
export function LoadStateText({ load }: { load: LoadView }) {
	const state = STATES[load.state];
	return (
		<span className="inline-flex items-center gap-1.5">
			<StatusDot tone={state.tone} size="xs" />
			{state.label}
			{progressOf(load)}
		</span>
	);
}

/** A load's state as a soft badge, with progress while it runs; beside a load's name. */
export function LoadStateBadge({ load }: { load: LoadView }) {
	const state = STATES[load.state];
	return (
		<Badge tone={BADGE_TONES[state.tone ?? "muted"]} variant="soft" size="sm">
			{state.label}
			{progressOf(load)}
		</Badge>
	);
}

/** The last load's time as its tile says it: `10:02` today, else as `when` says it. */
function lastAt(iso: string): string {
	return new Date(iso).toDateString() === new Date().toDateString()
		? clock(iso)
		: when(iso);
}

/** The first of this month, local midnight, as the engine reads a time. */
function monthStart(): string {
	const now = new Date();
	return new Date(now.getFullYear(), now.getMonth(), 1).toISOString();
}

export function LoadsPage() {
	const { graph = "" } = useParams();
	const [search, setSearch] = useSearchParams();
	const model = search.get("model") ?? undefined;
	const state = (search.get("state") as LoadState | null) ?? undefined;
	const by = search.get("by") ?? undefined;
	const q = search.get("q") ?? "";
	const me = useAuth().user;
	const [after, setAfter] = useState<string[]>([]);
	// `?open=upload`, `?open=dataset` or `?open=add`: Bring in what you have opens Upload (on a file or a
	// connection's dataset) or Add by hand here.
	const opening = search.get("open");
	const [uploading, setUploadingState] = useState<"file" | "dataset" | null>(
		opening === "upload" ? "file" : opening === "dataset" ? "dataset" : null,
	);
	const [adding, setAddingState] = useState(opening === "add");
	const [undoing, setUndoing] = useState<LoadView | null>(null);
	const closeOpening = () => {
		if (search.has("open"))
			setSearch(
				(now) => {
					now.delete("open");
					return now;
				},
				{ replace: true },
			);
	};
	// Bring in what you have may be opened from Loads itself, so the page follows `?open=` while mounted.
	useEffect(() => {
		if (opening === "upload") setUploadingState("file");
		if (opening === "dataset") setUploadingState("dataset");
		if (opening === "add") setAddingState(true);
	}, [opening]);
	/** Set one filter in the URL; the list starts again from the newest. */
	const filter = (name: "model" | "state" | "by" | "q", value: string) => {
		setAfter([]);
		setSearch(
			(now) => {
				if (value) now.set(name, value);
				else now.delete(name);
				return now;
			},
			{ replace: true },
		);
	};

	const since = useMemo(monthStart, []);
	const loads = useLoads(graph, {
		model,
		state,
		by,
		q: q || undefined,
		after: after.at(-1),
	});
	const summary = useLoadsSummary(graph, since).data;
	const activity = useActivity(graph, 371, model).data;
	const counts = useLoadCounts(graph).data;
	const hue = useHues(graph);
	const filtered = !!(model || state || by || q);
	// Who to narrow to: the signed-in person, and whoever the URL names; the engine lists no loaders.
	const people = [
		...(me
			? [{ value: me.username, label: me.display_name ?? me.username }]
			: []),
		...(by && by !== me?.username ? [{ value: by, label: by }] : []),
	];
	usePageStatus(
		summary
			? `${counted(summary.loads, "load")} · ${counted(summary.records_written, "record")} written this month`
			: null,
	);

	return (
		<div className="flex h-full flex-col gap-4 overflow-auto p-6">
			<PageTitle
				title="Loads"
				lead="Every write of data into a model, newest first. A load never deletes; Undo removes what it wrote."
				inline
				actions={
					<>
						<Button
							size="sm"
							variant="outline"
							onClick={() => setAddingState(true)}
						>
							<Pencil /> Add by hand
						</Button>
						<Button size="sm" onClick={() => setUploadingState("file")}>
							<Upload /> Upload a file
						</Button>
					</>
				}
			/>
			{activity && (
				<ActivityGrid
					title="Records written per day"
					summary={[
						"the last 53 weeks",
						`${counted(activity.totals.rows_refused, "row")} refused on ${counted(activity.totals.rows_refused_days, "day")}`,
					].join(" · ")}
					days={activity.days}
					value={(d) => d.records_written}
					marked={(d) => d.rows_refused > 0}
					label={(d) =>
						[
							dayName(d.day),
							counted(d.records_written, "record"),
							...(d.rows_refused
								? [`${counted(d.rows_refused, "row")} refused`]
								: []),
						].join(" · ")
					}
				/>
			)}
			{summary && (
				<MetricGrid columns={4}>
					<MetricTile
						label="Loads this month"
						value={summary.loads.toLocaleString()}
						caption={
							summary.running
								? `${summary.running.toLocaleString()} running`
								: "none running"
						}
						tone={summary.running ? "running" : undefined}
					/>
					<MetricTile
						label="Records written"
						value={summary.records_written.toLocaleString()}
						caption={[
							`by ${counted(summary.loads, "load")}`,
							...(["undone", "running"] as const)
								.filter((s) => summary.by_state[s])
								.map((s) => `${summary.by_state[s].toLocaleString()} ${s}`),
						].join("; ")}
					/>
					<MetricTile
						label="Rows refused"
						value={summary.rows_refused.toLocaleString()}
						caption={
							summary.rows_refused
								? `in ${counted(summary.loads_with_refusals, "load")} · download them from each`
								: "none this month"
						}
						tone={summary.rows_refused ? "warning" : undefined}
						flagged={summary.rows_refused > 0}
					/>
					<MetricTile
						label="Last load"
						value={summary.last ? lastAt(summary.last.at) : "—"}
						caption={
							summary.last
								? [summary.last.source, summary.last.by_name ?? summary.last.by]
										.filter(Boolean)
										.join(" · ")
								: "none this month"
						}
					/>
				</MetricGrid>
			)}

			<div className="flex flex-wrap items-center gap-2">
				<div className="w-72">
					<SearchInput
						inputSize="sm"
						aria-label="Find a load by file or source"
						placeholder="Find a load by file or source"
						value={q}
						onChange={(next) => filter("q", next)}
						clearable
					/>
				</div>
				<MultiFilterChip
					label="Into"
					allLabel="any model"
					multiple={false}
					options={Object.keys(counts?.by_model ?? {}).sort()}
					value={model ? [model] : []}
					onChange={(v) => filter("model", v[0] ?? "")}
				/>
				<MultiFilterChip
					label="By"
					allLabel="anyone"
					multiple={false}
					options={people}
					value={by ? [by] : []}
					onChange={(v) => filter("by", v[0] ?? "")}
				/>
				<MultiFilterChip
					label="State"
					allLabel="any"
					multiple={false}
					options={Object.keys(counts?.by_state ?? {}).map((s) => ({
						value: s,
						label: STATES[s as LoadState]?.label ?? s,
					}))}
					value={state ? [state] : []}
					onChange={(v) => filter("state", v[0] ?? "")}
				/>
			</div>

			{loads.isPending && <Loading />}
			{loads.isError && (
				<ErrorAlert error={loads.error} onRetry={() => void loads.refetch()} />
			)}
			{loads.data?.loads.length === 0 &&
				(filtered ? (
					<EmptyState
						title="No loads match"
						description="Nothing loaded matches the search and filters above."
					/>
				) : (
					<EmptyState
						title="No loads yet"
						description="A load writes the rows of a file or a dataset into one type, checks every row, and can be undone."
						actions={
							<>
								<Button size="sm" onClick={() => setUploadingState("file")}>
									Upload a file
								</Button>
								<Button
									size="sm"
									variant="outline"
									onClick={() => setUploadingState("dataset")}
								>
									Load from a connection
								</Button>
							</>
						}
					/>
				))}
			{loads.data && loads.data.loads.length > 0 && (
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
							<TableHead>
								<span className="sr-only">Actions</span>
							</TableHead>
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
										className="font-mono text-foreground no-underline"
										to={modelPaths.load(graph, l.id)}
									>
										{l.source}
									</Link>
								</TableCell>
								<TableCell>
									<span className="inline-flex items-center gap-2">
										<span
											aria-hidden
											className="size-2 shrink-0 rounded-full"
											style={{ background: dataVar(hue(l.model)) }}
										/>
										{l.model} › {l.type}
									</span>
								</TableCell>
								<TableCell className="text-muted-foreground">
									{HOW[l.how]}
								</TableCell>
								<TableCell>{l.by_name ?? l.by ?? "—"}</TableCell>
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
									<span className="inline-flex justify-end gap-1">
										{l.how !== "undo" && UNDOABLE.has(l.state) && (
											<Button
												size="xs"
												variant="ghost"
												onClick={() => setUndoing(l)}
											>
												Undo load
											</Button>
										)}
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
												Refused rows
											</Button>
										)}
									</span>
								</TableCell>
							</TableRow>
						))}
					</TableBody>
				</Table>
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
					from={uploading}
					onClose={() => {
						setUploadingState(null);
						closeOpening();
					}}
				/>
			)}
			{adding && (
				<AddDialog
					graph={graph}
					onClose={() => {
						setAddingState(false);
						closeOpening();
					}}
				/>
			)}
			<UndoDialog
				graph={graph}
				load={undoing}
				onClose={() => setUndoing(null)}
			/>
		</div>
	);
}
