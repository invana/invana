/**
 * Imports — the journal (docs/for-developers/modules/bring-data-in/features/inspect-what-landed.md IW7).
 *
 * One list of runs across every dataset in the Graph, newest first. The dataset
 * is not the way in: after a load, the question is *what happened*, and that is
 * answered in time order. A dataset is reached from the run that wrote it.
 *
 * A run reads top to bottom in the order an audit reads (IW7 · Surfaces):
 *
 * 1. **Outcome** — status, written of total, duration, who ran it, and the
 *    command it came from (BD10). A journal that cannot say who ran what is a
 *    status page.
 * 2. **Steps** — `dataset-import@1`, drawn by the session's own step card,
 *    because an import is a thinking and Studio grows no second run UI (BD8).
 * 3. **Reported** — rejections grouped by reason, the count as the headline (IW2).
 * 4. **Log** — what the run *saw*, on the kit's `Terminal`. The steps say what
 *    it did; both are needed (IW9).
 * 5. **What landed** — the model version and per-type counts, opening the
 *    dataset (IW5 · C10).
 *
 * Nothing here writes (IW3). Import is CLI and API only (BD6), and `invana
 * loader` opens no run at all, so the journal says so rather than letting a
 * bulk load look like nothing happened (IW11).
 */

import {
	useDatasetsQuery,
	useImportRunsQuery,
} from "@/hooks/queries/useDatasets";
import { type RunRow, useRunsJournalQuery } from "@/hooks/queries/useRuns";
import { formatRelativeTime } from "@/lib/time";
import { WorkRow } from "@/pages/graphs-detail/shared/WorkRow";
import type { Tone } from "@/pages/graphs-detail/shared/statusTone";
import type {
	DatasetSummary,
	ImportRunSummary,
	JobStatus,
	RecordCounts,
} from "@/types/datasets";
import { PanelSection } from "@/ui/PanelSection";
import { PanelStatusBar, StatusCount, StatusCrumb } from "@/ui/PanelStatusBar";
import { EmptyState, Spinner } from "@invana/ui";
import { Layers } from "lucide-react";
import { useEffect } from "react";

const STATUSES: readonly JobStatus[] = [
	"running",
	"succeeded",
	"failed",
	"cancelled",
];

/**
 * The journal body — everything the Imports panel drew, minus its chrome.
 *
 * It is a **drawer body** now, not a panel: `Runs` is the first drawer of the
 * Tasks stack, and the drawer draws the title, the count, the search and the
 * filter above it (graph-detail-page.md G32 · G33). A body that kept its own
 * `ListPanelChrome` would draw two headers over one list.
 *
 * Its drill-in is the URL's (`&run=`, `&dataset=`), because a drawer's detail
 * replaces that drawer's body and has to survive a reload like any other
 * region (G31).
 */
export interface ImportsJournalBodyProps {
	username: string;
	graphSlug: string;
	/** The run whose detail replaces the list, from `&run=`. */
	runId: string | null;
	onOpenRun: (id: string | null) => void;
	/** The dataset the inspector's provenance line asked for — a facet, not the list. */
	selectedDatasetId: string | null;
	onSelectDataset: (id: string | null) => void;
	/** The status the drawer's funnel is filtering on. */
	status: JobStatus | null;
}

export function ImportsJournalBody({
	username,
	graphSlug,
	runId,
	onOpenRun,
	selectedDatasetId,
	onSelectDataset,
	status,
}: ImportsJournalBodyProps) {
	// A node's provenance line asks for a dataset, and it asks from anywhere —
	// including while a run is open in this drawer. The dataset is what was
	// requested, so the open run steps aside rather than swallowing the jump.
	useEffect(() => {
		if (selectedDatasetId) onOpenRun(null);
	}, [selectedDatasetId, onOpenRun]);

	// The dataset facet is an import question, so it keeps reading the import
	// journal alone; with no dataset asked for, the drawer is the whole journal
	// — every run, whatever executed it (SR23).
	const faceted = useImportRunsQuery(username, graphSlug, {
		...(status ? { status } : {}),
		...(selectedDatasetId && !runId ? { dataset_id: selectedDatasetId } : {}),
	});
	const journal = useRunsJournalQuery(username, graphSlug, { status });
	const datasets = useDatasetsQuery(username, graphSlug);
	const runs = faceted.data?.runs ?? [];
	const openDataset = datasets.data?.find((d) => d.id === selectedDatasetId);

	if (openDataset) {
		return (
			<DatasetDetail
				dataset={openDataset}
				runs={runs}
				onBack={() => onSelectDataset(null)}
				onOpenRun={onOpenRun}
			/>
		);
	}
	return (
		<Journal
			rows={journal.rows}
			isLoading={journal.isLoading}
			status={status}
			onOpenRun={onOpenRun}
		/>
	);
}

/**
 * The statuses the journal filters on, offered by the Runs drawer's funnel.
 */
export const IMPORT_STATUSES = STATUSES;

/**
 * The journal itself: one row per run, newest first.
 *
 * The row says which dataset, against which model version, how much landed and
 * when — so the list can be read without opening anything, which is the whole
 * point of an audit journal.
 */
/**
 * The line under an ask row: what the plan did, in the same grammar `rowLine`
 * uses for a load — *what happened*, then *when*.
 *
 * `Execute 5/7` is the furthest step that is not merely queued, which is the
 * one fact a reader scanning a journal wants from a run still in flight.
 */
function askLine(row: RunRow): string {
	const t = row.thinking;
	if (!t) return "";
	const progress =
		t.steps_total > 0
			? `${t.step_label ?? "Queued"} ${t.steps_done}/${t.steps_total}`
			: (t.step_label ?? "Queued");
	const when = row.startedAt ? formatRelativeTime(new Date(row.startedAt)) : "";
	const served = t.served && t.served !== "yes" ? ` · served ${t.served}` : "";
	return [progress + served, when].filter(Boolean).join(" · ");
}

function Journal({
	rows,
	isLoading,
	status,
	onOpenRun,
}: {
	rows: RunRow[];
	isLoading: boolean;
	/** Only to word the empty state — the control itself is the drawer's funnel (G33). */
	status: JobStatus | null;
	onOpenRun: (id: string) => void;
}) {
	// Reported records are an import's fact; an ask has none, so the count is
	// over the import rows rather than over the journal.
	const reported = rows.reduce(
		(n, row) => n + (row.importRun?.error_count ?? 0),
		0,
	);
	const live = rows.filter((row) => isLive(row.status)).length;

	return (
		<div className="flex h-full min-h-0 flex-col">
			<div className="flex-1 overflow-y-auto">
				{isLoading ? (
					<div className="p-4">
						<Spinner />
					</div>
				) : rows.length === 0 ? (
					// Empty because nothing has been loaded, not because something
					// is broken — so the empty state is the command, not an apology.
					<EmptyState
						className="p-4"
						title={status ? `No ${status} runs` : "Nothing has run yet"}
						description={
							status ? (
								"Nothing in this Graph finished that way."
							) : (
								<>
									Invana is the destination. Whatever already extracts your data
									writes a folder, then calls{" "}
									<code className="font-mono text-xs">
										invana datasets import --model &lt;name&gt;
									</code>
									. A run appears here the moment it starts.
									<span className="mt-2 block">
										<code className="font-mono text-xs">invana loader</code> is
										the fast path — pass{" "}
										<code className="font-mono text-xs">
											--graph &lt;username&gt;/&lt;slug&gt;
										</code>{" "}
										and its load appears here too, marked as the bulk load it
										is.
									</span>
								</>
							)
						}
					/>
				) : (
					rows.map((row) => (
						<WorkRow
							key={row.id}
							onClick={() => onOpenRun(row.id)}
							tone={toneFor(row.status)}
							live={isLive(row.status)}
							title={row.title}
							subtitle={
								<span className="truncate">
									{row.importRun ? rowLine(row.importRun) : askLine(row)}
								</span>
							}
							status={row.status}
							statusTone={toneFor(row.status)}
						/>
					))
				)}
			</div>

			<PanelStatusBar
				left={<StatusCrumb active>Runs</StatusCrumb>}
				middle={[
					...(live
						? [
								<StatusCount key="live" tone="running">
									{live} running
								</StatusCount>,
							]
						: []),
					...(reported
						? [
								<StatusCount key="reported" tone="warning">
									{reported.toLocaleString()} reported
								</StatusCount>,
							]
						: []),
				]}
				right="import is CLI and API"
			/>
		</div>
	);
}

/**
 * A dataset, reached from the run that wrote it (IW7).
 *
 * Per-type counts and the model version they were checked against — a count
 * with no version behind it is a number nobody can check (IW5).
 */
function DatasetDetail({
	dataset,
	runs,
	onBack,
	onOpenRun,
}: {
	dataset: DatasetSummary;
	runs: ImportRunSummary[];
	onBack: () => void;
	onOpenRun: (id: string) => void;
}) {
	const nodes = Object.entries(dataset.record_counts.nodes ?? {});
	const edges = Object.entries(dataset.record_counts.edges ?? {});
	const mine = runs.filter((run) => run.dataset_id === dataset.id);

	return (
		<div className="flex h-full min-h-0 flex-col">
			<div className="flex items-center gap-2 border-b px-3 py-1.5">
				<button
					type="button"
					onClick={onBack}
					className="shrink-0 text-sm text-muted-foreground hover:text-foreground"
				>
					← Imports
				</button>
			</div>

			<div className="min-h-0 flex-1 overflow-y-auto">
				<PanelSection title="Validated against">
					{dataset.model_name ? (
						<p className="text-sm">
							<span className="font-medium">{dataset.model_name}</span>
							{dataset.model_version ? (
								<span className="text-muted-foreground">
									{" "}
									@ v{dataset.model_version}
								</span>
							) : null}
						</p>
					) : (
						<p className="text-sm text-muted-foreground">
							No model bound. A dataset states what it conforms to — nothing is
							inferred.
						</p>
					)}
					{dataset.storage_uri ? (
						<p className="mt-1 truncate font-mono text-xs text-muted-foreground">
							{dataset.storage_uri}
						</p>
					) : null}
				</PanelSection>

				<PanelSection title="What landed">
					{nodes.length === 0 && edges.length === 0 ? (
						<p className="text-sm text-muted-foreground">
							Nothing written yet.
						</p>
					) : (
						<div className="space-y-0.5 text-sm">
							{[...nodes, ...edges].map(([type, count]) => (
								<div key={type} className="flex items-baseline gap-3">
									<span className="min-w-0 flex-1 truncate">{type}</span>
									<span className="tabular-nums text-muted-foreground">
										{count.toLocaleString()}
									</span>
								</div>
							))}
						</div>
					)}
				</PanelSection>

				<PanelSection title="Runs" hint={`${mine.length}`}>
					{mine.length === 0 ? (
						<p className="text-sm text-muted-foreground">
							No run in the current journal page wrote this dataset.
						</p>
					) : (
						mine.map((run) => (
							<button
								key={run.id}
								type="button"
								onClick={() => onOpenRun(run.id)}
								className="flex w-full items-baseline gap-2 py-1 text-left text-sm"
							>
								<span className={statusClass(run.status)}>{run.status}</span>
								<span className="min-w-0 flex-1 truncate text-muted-foreground">
									{run.records_processed.toLocaleString()} written ·{" "}
									{relative(run.created_at)}
								</span>
							</button>
						))
					)}
				</PanelSection>
			</div>

			<PanelStatusBar
				left={
					<>
						<StatusCrumb onClick={onBack}>Imports</StatusCrumb>
						<StatusCrumb active>{dataset.name}</StatusCrumb>
					</>
				}
				middle={[
					<StatusCount key="type">
						<Layers className="mr-1 inline h-3 w-3" />
						{typeSummary(dataset.record_counts)}
					</StatusCount>,
				]}
				right="read-only — import is CLI and API"
			/>
		</div>
	);
}

/** `NewsArticles @ v3 · 12,480 of 12,487 written · 4.2 s · 2h ago`. */
function rowLine(run: ImportRunSummary): string {
	const seconds = durationSeconds(run.started_at, run.finished_at);
	return [
		run.kind === "bulk"
			? "bulk load"
			: run.model_name
				? `${run.model_name}${run.model_version ? ` @ v${run.model_version}` : ""}`
				: "no model",
		`${run.records_processed.toLocaleString()} of ${run.records_total.toLocaleString()} written`,
		seconds !== null ? `${seconds.toFixed(1)} s` : null,
		relative(run.created_at),
	]
		.filter(Boolean)
		.join(" · ");
}

function durationSeconds(
	started: string | null,
	finished: string | null,
): number | null {
	if (!started || !finished) return null;
	return (new Date(finished).getTime() - new Date(started).getTime()) / 1000;
}

function relative(iso: string): string {
	return formatRelativeTime(new Date(iso));
}

function typeSummary(counts: RecordCounts): string {
	const entries = [
		...Object.entries(counts.nodes ?? {}),
		...Object.entries(counts.edges ?? {}),
	];
	if (entries.length === 0) return "nothing written yet";
	return entries
		.slice(0, 3)
		.map(([type, n]) => `${n.toLocaleString()} ${type}`)
		.join(" · ");
}

const isLive = (status: string): boolean =>
	status === "queued" || status === "running";

function statusClass(status: JobStatus | string): string {
	if (status === "failed") return "font-medium text-destructive";
	if (status === "succeeded") return "font-medium text-success";
	if (status === "running") return "font-medium text-primary";
	return "font-medium";
}

/** An import run's status, in the shared vocabulary (statusTone.ts). */
function toneFor(status: string | null): Tone {
	if (status === "failed") return "error";
	if (status === "running") return "running";
	if (status === "succeeded") return "success";
	return "muted";
}
