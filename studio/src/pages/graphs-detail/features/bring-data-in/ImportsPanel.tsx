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
	useImportRunQuery,
	useImportRunReportQuery,
	useImportRunsQuery,
} from "@/hooks/queries/useDatasets";
import { formatRelativeTime } from "@/lib/time";
import { StepList } from "@/pages/graphs-detail/features/ask/assistant/SessionSteps";
import { ListPanelChrome } from "@/pages/graphs-detail/shared/ListPanel";
import { WorkRow } from "@/pages/graphs-detail/shared/WorkRow";
import type { Tone } from "@/pages/graphs-detail/shared/statusTone";
import { thinkingsApi } from "@/services/api/thinkings";
import type {
	DatasetSummary,
	ImportRunResponse,
	ImportRunSummary,
	JobStatus,
	LogLine,
	RecordCounts,
} from "@/types/datasets";
import { PanelSection } from "@/ui/PanelSection";
import { PanelStatusBar, StatusCount, StatusCrumb } from "@/ui/PanelStatusBar";
import {
	Breadcrumb,
	BreadcrumbItem,
	BreadcrumbList,
	BreadcrumbPage,
	BreadcrumbSeparator,
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuRadioGroup,
	DropdownMenuRadioItem,
	DropdownMenuTrigger,
	EmptyState,
	FilterBar,
	FilterChip,
	PropertyList,
	PropertyRow,
	Spinner,
	Terminal,
	TerminalLine,
} from "@invana/ui";
import { useQuery } from "@tanstack/react-query";
import { History, Layers } from "lucide-react";
import { useEffect, useState } from "react";

const STATUSES: readonly JobStatus[] = [
	"running",
	"succeeded",
	"failed",
	"cancelled",
];

interface Props {
	username: string;
	graphSlug: string;
	onClose?: () => void;
	/** The dataset the inspector's provenance line asked for — a facet, not the list. */
	selectedDatasetId: string | null;
	onSelectDataset: (id: string | null) => void;
	/** Opens the run's trace — the same step card an answer uses (BD8). */
	onOpenRun?: (thinkingId: string) => void;
}

export function ImportsPanel({
	username,
	graphSlug,
	onClose,
	selectedDatasetId,
	onSelectDataset,
	onOpenRun,
}: Props) {
	const [runId, setRunId] = useState<string | null>(null);
	const [status, setStatus] = useState<JobStatus | null>(null);

	// A node's provenance line asks for a dataset, and it asks from anywhere —
	// including while a run is open in this panel. The dataset is what was
	// requested, so the open run steps aside rather than swallowing the jump.
	useEffect(() => {
		if (selectedDatasetId) setRunId(null);
	}, [selectedDatasetId]);

	const journal = useImportRunsQuery(username, graphSlug, {
		...(status ? { status } : {}),
		...(selectedDatasetId && !runId ? { dataset_id: selectedDatasetId } : {}),
	});
	const datasets = useDatasetsQuery(username, graphSlug);
	const runs = journal.data?.runs ?? [];

	const openDataset = datasets.data?.find((d) => d.id === selectedDatasetId);
	const trail = runId
		? runs.find((r) => r.id === runId)?.dataset_name
		: openDataset?.name;

	return (
		<ListPanelChrome
			title={
				trail ? (
					<Breadcrumb>
						<BreadcrumbList className="gap-1 font-semibold sm:gap-1">
							<BreadcrumbItem>Imports</BreadcrumbItem>
							<BreadcrumbSeparator />
							<BreadcrumbItem className="min-w-0">
								<BreadcrumbPage className="truncate font-semibold">
									{trail}
								</BreadcrumbPage>
							</BreadcrumbItem>
						</BreadcrumbList>
					</Breadcrumb>
				) : (
					"Imports"
				)
			}
			icon={History}
			onRefresh={() => journal.refetch()}
			isRefreshing={journal.isFetching}
			searchable={false}
			listControls={false}
			onClose={onClose}
		>
			{() => {
				if (runId) {
					return (
						<RunDetail
							username={username}
							graphSlug={graphSlug}
							runId={runId}
							onBack={() => setRunId(null)}
							onOpenDataset={(id) => {
								setRunId(null);
								onSelectDataset(id);
							}}
							onOpenRun={onOpenRun}
						/>
					);
				}
				if (openDataset) {
					return (
						<DatasetDetail
							dataset={openDataset}
							runs={runs}
							onBack={() => onSelectDataset(null)}
							onOpenRun={setRunId}
						/>
					);
				}
				return (
					<Journal
						runs={runs}
						isLoading={journal.isLoading}
						status={status}
						onStatus={setStatus}
						onOpenRun={setRunId}
					/>
				);
			}}
		</ListPanelChrome>
	);
}

/**
 * The journal itself: one row per run, newest first.
 *
 * The row says which dataset, against which model version, how much landed and
 * when — so the list can be read without opening anything, which is the whole
 * point of an audit journal.
 */
function Journal({
	runs,
	isLoading,
	status,
	onStatus,
	onOpenRun,
}: {
	runs: ImportRunSummary[];
	isLoading: boolean;
	status: JobStatus | null;
	onStatus: (s: JobStatus | null) => void;
	onOpenRun: (id: string) => void;
}) {
	const reported = runs.reduce((n, run) => n + run.error_count, 0);
	const live = runs.filter((run) => isLive(run.status)).length;

	return (
		<div className="flex h-full min-h-0 flex-col">
			<FilterBar
				className="shrink-0"
				summary={`${runs.length} run${runs.length === 1 ? "" : "s"}`}
			>
				<DropdownMenu>
					<DropdownMenuTrigger asChild>
						<FilterChip
							label="status"
							value={status ?? undefined}
							active={!!status}
						/>
					</DropdownMenuTrigger>
					<DropdownMenuContent align="start">
						<DropdownMenuRadioGroup
							value={status ?? "all"}
							onValueChange={(v) =>
								onStatus(v === "all" ? null : (v as JobStatus))
							}
						>
							<DropdownMenuRadioItem value="all">
								all statuses
							</DropdownMenuRadioItem>
							{STATUSES.map((s) => (
								<DropdownMenuRadioItem key={s} value={s}>
									{s}
								</DropdownMenuRadioItem>
							))}
						</DropdownMenuRadioGroup>
					</DropdownMenuContent>
				</DropdownMenu>
			</FilterBar>

			<div className="flex-1 overflow-y-auto">
				{isLoading ? (
					<div className="p-4">
						<Spinner />
					</div>
				) : runs.length === 0 ? (
					// Empty because nothing has been loaded, not because something
					// is broken — so the empty state is the command, not an apology.
					<EmptyState
						className="p-4"
						title={status ? `No ${status} runs` : "No imports yet"}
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
					runs.map((run) => (
						<WorkRow
							key={run.id}
							onClick={() => onOpenRun(run.id)}
							tone={toneFor(run.status)}
							live={isLive(run.status)}
							title={run.dataset_name ?? "dataset removed"}
							subtitle={<span className="truncate">{rowLine(run)}</span>}
							status={run.status}
							statusTone={toneFor(run.status)}
						/>
					))
				)}
			</div>

			<PanelStatusBar
				left={<StatusCrumb active>Imports</StatusCrumb>}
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

/** One run, in the order an audit reads it. */
function RunDetail({
	username,
	graphSlug,
	runId,
	onBack,
	onOpenDataset,
	onOpenRun,
}: {
	username: string;
	graphSlug: string;
	runId: string;
	onBack: () => void;
	onOpenDataset: (id: string | null) => void;
	onOpenRun?: (thinkingId: string) => void;
}) {
	const run = useImportRunQuery(username, graphSlug, runId);
	const report = useImportRunReportQuery(username, graphSlug, runId);
	const data = run.data;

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
				{run.isLoading || !data ? (
					<div className="p-4">
						<Spinner />
					</div>
				) : (
					<>
						<PanelSection title="Outcome" hint={relative(data.created_at)}>
							<Outcome run={data} />
						</PanelSection>

						{data.kind === "bulk" ? (
							// No steps, because there were none. Saying so where the trace
							// would be is what keeps a bulk load from reading like an
							// audited one (IW11).
							<PanelSection title="Bulk load" hint="invana loader">
								<p className="text-sm text-muted-foreground">
									Written straight through the connector: no per-record
									validation, no rejection report and no provenance. The counts
									are the loader's own. To be able to trace a number back to the
									record behind it, import against a model with{" "}
									<code className="font-mono text-xs">
										invana datasets import
									</code>
									.
								</p>
							</PanelSection>
						) : null}

						{data.thinking_id ? (
							<PanelSection title="Steps" hint="dataset-import@1">
								{/* The same card an answer uses — no second run UI (BD8). */}
								<RunTrace
									username={username}
									graphSlug={graphSlug}
									thinkingId={data.thinking_id}
								/>
								<button
									type="button"
									disabled={!onOpenRun}
									onClick={() => onOpenRun?.(data.thinking_id as string)}
									className="pt-1.5 font-mono text-xs text-muted-foreground hover:text-foreground"
								>
									open trace {data.thinking_id.slice(0, 8)}
								</button>
							</PanelSection>
						) : null}

						{report.data?.groups.length ? (
							<PanelSection
								title="Reported"
								hint={`${report.data.reported.toLocaleString()} records`}
							>
								{/* Grouped by reason: one bad column is one line (IW2). */}
								{report.data.groups.map((group) => (
									<div
										key={group.reason}
										className="border-b py-1.5 last:border-b-0"
									>
										<div className="flex items-baseline gap-2 text-sm">
											<span className="w-14 shrink-0 tabular-nums text-warning">
												{group.count.toLocaleString()}
											</span>
											<span className="min-w-0 flex-1 truncate">
												{group.reason.replace(/_/g, " ")}
											</span>
										</div>
										{group.samples[0]?.message ? (
											<p className="ml-16 truncate text-xs text-muted-foreground">
												{group.samples[0].message}
											</p>
										) : null}
									</div>
								))}
								<p className="pt-1.5 text-xs text-muted-foreground">
									Reported, not written. A rejected record never lands as a
									partial row, and never disappears without a reason.
								</p>
							</PanelSection>
						) : null}

						<RunLog logs={data.logs ?? []} />

						<PanelSection title="What landed">
							<WhatLanded run={data} onOpenDataset={onOpenDataset} />
						</PanelSection>
					</>
				)}
			</div>

			<PanelStatusBar
				left={<StatusCrumb active>{data?.dataset_name ?? "run"}</StatusCrumb>}
				middle={[
					<StatusCount key="status" tone={toneFor(data?.status ?? null)}>
						{data?.status ?? "…"}
					</StatusCount>,
				]}
				right="read-only — import is CLI and API"
			/>
		</div>
	);
}

/** Status, counts, duration, and who ran what (BD10). */
function Outcome({ run }: { run: ImportRunResponse }) {
	const seconds = durationSeconds(run.started_at, run.finished_at);
	return (
		<PropertyList labelWidth={92}>
			<PropertyRow label="Status">
				<span className={statusClass(run.status)}>{run.status}</span>
			</PropertyRow>
			<PropertyRow label="Written">
				{run.records_processed.toLocaleString()} of{" "}
				{run.records_total.toLocaleString()}
				{run.error_count ? (
					<span className="text-warning">
						{" "}
						· {run.error_count.toLocaleString()} reported, not written
					</span>
				) : null}
			</PropertyRow>
			{seconds !== null ? (
				<PropertyRow label="Took">{seconds.toFixed(1)} s</PropertyRow>
			) : null}
			<PropertyRow label="Ran by">
				{run.actor_label ?? "unrecorded — this run predates the journal"}
			</PropertyRow>
			{run.invocation ? (
				<PropertyRow label="Command" mono>
					{run.invocation}
				</PropertyRow>
			) : null}
		</PropertyList>
	);
}

/**
 * What the run saw, as it printed it (IW9).
 *
 * The kit's `Terminal` is the surface for this on purpose: some of this
 * product's work happens outside Studio, and a run's own lines are shown as
 * lines rather than redrawn as a table of events.
 */
function RunLog({ logs }: { logs: LogLine[] }) {
	const [level, setLevel] = useState<string | null>(null);
	if (logs.length === 0) return null;

	const levels = [...new Set(logs.map((l) => l.level))];
	const shown = level ? logs.filter((l) => l.level === level) : logs;

	return (
		<PanelSection
			title="Log"
			hint={`${shown.length} line${shown.length === 1 ? "" : "s"}`}
			action={
				levels.length > 1 ? (
					<DropdownMenu>
						<DropdownMenuTrigger asChild>
							<FilterChip
								label="level"
								value={level ?? undefined}
								active={!!level}
							/>
						</DropdownMenuTrigger>
						<DropdownMenuContent align="end">
							<DropdownMenuRadioGroup
								value={level ?? "all"}
								onValueChange={(v) => setLevel(v === "all" ? null : v)}
							>
								<DropdownMenuRadioItem value="all">
									all levels
								</DropdownMenuRadioItem>
								{levels.map((l) => (
									<DropdownMenuRadioItem key={l} value={l}>
										{l}
									</DropdownMenuRadioItem>
								))}
							</DropdownMenuRadioGroup>
						</DropdownMenuContent>
					</DropdownMenu>
				) : null
			}
		>
			<Terminal
				columnTemplate="64px minmax(0,1fr)"
				className="max-h-64 overflow-y-auto"
			>
				{shown.map((line, i) => (
					<TerminalLine
						// biome-ignore lint/suspicious/noArrayIndexKey: log lines have no id and never reorder
						key={i}
						kind={line.level === "error" ? "prompt" : "output"}
						columns={[line.stage, line.message]}
						className={line.level === "error" ? "text-destructive" : undefined}
					/>
				))}
			</Terminal>
		</PanelSection>
	);
}

/** The model version behind the counts (IW5), and the way into the dataset (C10). */
function WhatLanded({
	run,
	onOpenDataset,
}: {
	run: ImportRunResponse;
	onOpenDataset: (id: string | null) => void;
}) {
	return (
		<div className="space-y-1.5 text-sm">
			{run.model_name ? (
				<p>
					Validated against{" "}
					<span className="font-medium">{run.model_name}</span>
					{run.model_version ? (
						<span className="text-muted-foreground">
							{" "}
							@ v{run.model_version}
						</span>
					) : null}
					<span className="block text-xs text-muted-foreground">
						the model was authored first; the run checked every record against
						it
					</span>
				</p>
			) : run.kind === "bulk" ? (
				<p className="text-muted-foreground">
					Validated against nothing — the fast path checks no records.
				</p>
			) : (
				<p className="text-muted-foreground">
					No model bound. A dataset states what it conforms to — nothing is
					inferred.
				</p>
			)}
			{run.dataset_id ? (
				<button
					type="button"
					onClick={() => onOpenDataset(run.dataset_id)}
					className="text-primary hover:underline"
				>
					Open {run.dataset_name ?? "dataset"} →
				</button>
			) : null}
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

/**
 * The run's four steps, rendered by the session's own component.
 *
 * `validate_records · write_graph · stitch · snapshot_model` — written directly
 * rather than planned (LD6), and shown here exactly as an answer's steps are,
 * with the same statuses, the same durations and the same failure vocabulary.
 */
function RunTrace({
	username,
	graphSlug,
	thinkingId,
}: {
	username: string;
	graphSlug: string;
	thinkingId: string;
}) {
	const thinking = useQuery({
		queryKey: ["thinkings", username, graphSlug, thinkingId] as const,
		queryFn: () => thinkingsApi.get(username, graphSlug, thinkingId),
	});

	if (thinking.isLoading) return <Spinner />;
	if (!thinking.data) {
		return (
			<p className="text-sm text-muted-foreground">
				This run's trace has been pruned. Its counts stay on the run.
			</p>
		);
	}
	return <StepList steps={thinking.data.steps} />;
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

const isLive = (status: JobStatus): boolean =>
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
