/**
 * Every load into the Graph's models, newest first: the tiles for the last
 * seven days (the engine's summary), the loads filtered by the model they wrote
 * into or their state (the tree column sets both), and per row its counts, its
 * state and Refused rows. Upload a file opens Upload; Add by hand opens its
 * forms.
 */
import {
	Badge,
	Button,
	EmptyState,
	MetricGrid,
	MetricTile,
	Spinner,
	StatusDot,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useRole } from "@invana-studio/auth";
import { ChevronRight, Download, Pencil, Upload } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { modelPaths } from "@/model/paths";
import { AddDialog } from "./AddDialog";
import { when } from "./format";
import {
	download,
	type LoadState,
	type LoadView,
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
	const { canModel } = useRole();
	const model = search.get("model") ?? undefined;
	const state = (search.get("state") as LoadState | null) ?? undefined;
	const [after, setAfter] = useState<string[]>([]);
	const [uploading, setUploading] = useState(false);
	const [adding, setAdding] = useState(false);
	// The tree column's + (Upload a file) arrives as `?upload=1`.
	useEffect(() => {
		if (search.get("upload") !== "1") return;
		setUploading(true);
		setSearch(
			(now) => {
				now.delete("upload");
				return now;
			},
			{ replace: true },
		);
	}, [search, setSearch]);
	const loads = useLoads(graph, { model, state, after: after.at(-1) });
	const summary = useLoadsSummary(graph).data;

	return (
		<div className="flex h-full flex-col gap-4 overflow-auto p-6">
			<div className="flex items-start gap-4">
				<div className="flex flex-1 flex-col gap-1">
					<h1 className="font-semibold text-xl">Loads</h1>
					<p className="text-muted-foreground">
						Every write of data into a model, newest first. A load never
						deletes; Undo removes what it wrote.
					</p>
				</div>
				{canModel && (
					<>
						<Button size="sm" variant="outline" onClick={() => setAdding(true)}>
							<Pencil /> Add by hand
						</Button>
						<Button size="sm" onClick={() => setUploading(true)}>
							<Upload /> Upload a file
						</Button>
					</>
				)}
			</div>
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
			{loads.isPending && <Spinner />}
			{loads.isError && (
				<p role="alert" className="text-destructive">
					{problemMessage(loads.error)}
				</p>
			)}
			{loads.data?.loads.length === 0 && (
				<EmptyState
					title="No loads yet"
					description="Upload a CSV, JSON or JSON Lines file into a type, and it shows here."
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
				<UploadDialog graph={graph} onClose={() => setUploading(false)} />
			)}
			{adding && <AddDialog graph={graph} onClose={() => setAdding(false)} />}
		</div>
	);
}
