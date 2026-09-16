/**
 * A run, read end to end in the drawer — **version C** ([§3b](../../../../../docs/for-developers/building-studio/graph-detail-page.md)).
 *
 * Three bands, and nothing else is needed to read a run:
 *
 * | Band | Answers |
 * |---|---|
 * | `Stats` | *what happened* — written, reported, duration, retries, lanes, cost |
 * | `Performance` | *where did the time go* — the Gantt, one row per Task on the run's own clock |
 * | `Log` | *why* — live, tailing, filterable by task and level, taking the height that is left |
 *
 * **A run in flight and a run that finished are the same three bands** (SR16).
 * The Gantt grows a *now* line and an unfilled bar, Stats climb, the log tails,
 * and the foot offers `Cancel` while the run is non-terminal — there is no
 * separate live view to build or to keep honest.
 *
 * **Picking a Task filters the log to it** (SR15). A Gantt row and a log line
 * are the same Task seen twice, and they say the same word for it because the
 * engine stamps each line with the `task_key` its trace gave the step — so the
 * debugging loop (*which one was slow → what did it say*) never leaves the
 * column.
 */

import {
	useImportRunQuery,
	useImportRunReportQuery,
} from "@/hooks/queries/useDatasets";
import { useRunsJournalQuery } from "@/hooks/queries/useRuns";
import { formatDuration, formatRelativeTime } from "@/lib/time";
import { thinkingsApi } from "@/services/api/thinkings";
import type { ImportRunResponse, LogLine } from "@/types/datasets";
import type { ThinkingStep } from "@/types/thinking";
import {
	Badge,
	Eyebrow,
	MetricGrid,
	MetricTile,
	Spinner,
	TaskGantt,
	type TaskGanttStatus,
	type TaskGanttTask,
	Terminal,
	TerminalLine,
	cn,
} from "@invana/ui";
import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";

const LIVE_STATUSES = new Set(["queued", "running"]);

export interface RunDetailDrawerProps {
	username: string;
	graphSlug: string;
	runId: string;
}

export function RunDetailDrawer({
	username,
	graphSlug,
	runId,
}: RunDetailDrawerProps) {
	// Which journal row this is. The list is already in cache, so asking it what
	// kind of run was opened costs nothing — and it is the only thing that knows:
	// `?run=` carries an id, and an import job id and a thinking id look alike
	// (SR23). Until M3 gives both one table, the row is the discriminator.
	const journal = useRunsJournalQuery(username, graphSlug);
	const kind = journal.rows.find((r) => r.id === runId)?.kind;
	if (kind === "ask") {
		return (
			<AskRunDetail username={username} graphSlug={graphSlug} id={runId} />
		);
	}
	return (
		<ImportRunDetail username={username} graphSlug={graphSlug} runId={runId} />
	);
}

/**
 * A run that answered a question — the same three bands as a load, minus the
 * two a load owns.
 *
 * There is no `Written`/`Reported` tile because an ask writes no records, and
 * no Log band because a thinking's lines go to the stream rather than to a
 * stored log — SR17's `result.json` is what fills that gap, and it arrives with
 * S4. What a reader comes here for now is *which Tasks ran and where the time
 * went*, and that is the Gantt, reading the same trace a load's does (SR21).
 */
function AskRunDetail({
	username,
	graphSlug,
	id,
}: {
	username: string;
	graphSlug: string;
	id: string;
}) {
	const trace = useQuery({
		queryKey: ["thinkings", username, graphSlug, id] as const,
		queryFn: () => thinkingsApi.get(username, graphSlug, id),
	});
	const [task, setTask] = useState<string | null>(null);
	const steps = trace.data?.steps ?? [];
	const live = LIVE_STATUSES.has(trace.data?.status ?? "");

	const tasks: TaskGanttTask[] = useMemo(
		() =>
			steps.map((s) => ({
				key: s.taskKey,
				label: s.label || s.taskKey,
				status: s.status as TaskGanttStatus,
				startedAt: s.startedAt,
				finishedAt: s.finishedAt,
				log: s.detail || undefined,
				result: s.output,
				error: s.error
					? {
							code: s.error.cls,
							message: s.error.message,
							detail: s.error.cause,
						}
					: undefined,
			})),
		[steps],
	);

	if (trace.isLoading) {
		return (
			<div className="p-4">
				<Spinner />
			</div>
		);
	}
	if (!trace.data) {
		return (
			<p className="p-4 text-sm text-muted-foreground">
				This run's trace has been pruned.
			</p>
		);
	}

	const done = steps.filter((s) => s.finishedAt).length;
	const retried = steps.filter((s) => s.attempt > 1);
	const first = steps.find((s) => s.startedAt)?.startedAt ?? null;
	const last =
		[...steps].reverse().find((s) => s.finishedAt)?.finishedAt ?? null;
	const ms = durationMs(first, last);

	return (
		<div className="flex h-full min-h-0 flex-col">
			<div className="shrink-0 border-b p-3">
				<Eyebrow>Stats</Eyebrow>
				<MetricGrid minTileWidth={110} className="mt-1.5">
					<MetricTile
						label="Tasks"
						value={steps.length}
						caption={`${done} finished`}
					/>
					<MetricTile
						label="Duration"
						value={ms == null ? "—" : formatDuration(ms)}
						caption={trace.data.status}
					/>
					<MetricTile
						label="Retries"
						value={retried.length}
						caption={retried.length ? retried[0].taskKey : "none"}
					/>
					<MetricTile
						label="Cost"
						value={tokensOf(steps) ? "—" : "$0.00"}
						caption={tokensOf(steps) ? "tokens only" : "no llm"}
					/>
				</MetricGrid>
			</div>

			<div className="min-h-0 flex-1 overflow-y-auto p-3">
				<Eyebrow aside={performanceAside(steps, task)}>Performance</Eyebrow>
				{tasks.length ? (
					<TaskGantt
						className="mt-1.5"
						tasks={tasks}
						origin={first ?? undefined}
						density="compact"
						labelWidth={112}
						nowMs={live ? Date.now() : undefined}
						openEnded={live}
						selectedKey={task}
						onSelectTask={(key) => setTask((c) => (c === key ? null : key))}
					/>
				) : (
					<p className="mt-1.5 text-sm text-muted-foreground">
						No Tasks recorded for this run.
					</p>
				)}
			</div>
		</div>
	);
}

function ImportRunDetail({ username, graphSlug, runId }: RunDetailDrawerProps) {
	const run = useImportRunQuery(username, graphSlug, runId);
	const report = useImportRunReportQuery(username, graphSlug, runId);
	const data = run.data;

	// The trace is the Gantt's rows. A run whose trace was pruned still has its
	// counts and its log, so the band says so rather than drawing nothing.
	const trace = useQuery({
		queryKey: ["thinkings", username, graphSlug, data?.thinking_id] as const,
		queryFn: () =>
			thinkingsApi.get(username, graphSlug, data?.thinking_id as string),
		enabled: Boolean(data?.thinking_id),
	});

	// SR15 — the Task the log is narrowed to, set by picking a Gantt row.
	const [task, setTask] = useState<string | null>(null);
	const [level, setLevel] = useState<string | null>(null);

	if (run.isLoading || !data) {
		return (
			<div className="p-4">
				<Spinner />
			</div>
		);
	}

	const live = LIVE_STATUSES.has(data.status);
	const steps = trace.data?.steps ?? [];

	return (
		<div className="flex h-full min-h-0 flex-col">
			<RunIdentity run={data} />

			<div className="shrink-0 border-b p-3">
				<Eyebrow>Stats</Eyebrow>
				<RunStats
					run={data}
					steps={steps}
					reasons={report.data?.groups.length ?? 0}
				/>
			</div>

			<div className="shrink-0 border-b p-3">
				<Eyebrow aside={performanceAside(steps, task)}>Performance</Eyebrow>
				{/* Filtered to one Task, the band folds to its summary line and hands
				    the height to the log — the chart is how a Task is *picked*, and
				    once one is picked the question it answers has been answered (C5).
				    Clearing the chip brings it back. */}
				{task ? null : (
					<RunPerformance
						run={data}
						steps={steps}
						pruned={
							Boolean(data.thinking_id) && !trace.isLoading && !trace.data
						}
						live={live}
						selected={task}
						onSelect={(key) => setTask((c) => (c === key ? null : key))}
					/>
				)}
			</div>

			{/* The log takes every pixel that is left — it is the band a reader
			    stays in, and the two above it are fixed height. */}
			<RunLog
				lines={data.logs}
				task={task}
				onTask={setTask}
				level={level}
				onLevel={setLevel}
				live={live}
				taskKeys={steps.map((s) => s.taskKey)}
			/>
		</div>
	);
}

/** `orders.csv → Brokerage.Order` · `import` · `succeeded` · who · when. */
function RunIdentity({ run }: { run: ImportRunResponse }) {
	return (
		<div className="shrink-0 border-b px-3 py-2">
			<p className="truncate font-semibold">
				{run.dataset_name ?? "—"}
				{run.model_name ? (
					<span className="text-muted-foreground">
						{" → "}
						{run.model_name}
					</span>
				) : null}
			</p>
			<div className="mt-1 flex flex-wrap items-center gap-1.5 text-meta text-muted-foreground">
				<Badge variant="outline">{run.kind}</Badge>
				<Badge variant={run.status === "failed" ? "destructive" : "secondary"}>
					{run.status}
				</Badge>
				{run.actor_label ? <span>by {run.actor_label}</span> : null}
				{run.invocation ? <span>· {run.invocation}</span> : null}
				<span className="ml-auto">
					{formatRelativeTime(new Date(run.created_at))}
				</span>
			</div>
		</div>
	);
}

/**
 * Six tiles. Every one carries its denominator or its caveat — a tile that
 * says `47` and nothing else invites the reader to supply their own
 * denominator.
 *
 * `Lanes` and `Cost` are the two this data cannot answer yet: an import walks
 * no lanes and spends no tokens, and both become real when a run's own
 * `result.json` fills them (SR17). They read `—` rather than `0`, because a
 * zero is a measurement and this is an absence.
 */
function RunStats({
	run,
	steps,
	reasons,
}: {
	run: ImportRunResponse;
	steps: ThinkingStep[];
	reasons: number;
}) {
	const ms = durationMs(run.started_at, run.finished_at);
	const retried = steps.filter((s) => s.attempt > 1);

	return (
		<MetricGrid minTileWidth={110} className="mt-1.5">
			<MetricTile
				label="Written"
				value={run.records_processed.toLocaleString()}
				caption={`of ${run.records_total.toLocaleString()}`}
			/>
			<MetricTile
				label="Reported"
				value={run.error_count.toLocaleString()}
				caption={
					reasons ? `${reasons} reason${reasons === 1 ? "" : "s"}` : "none"
				}
			/>
			<MetricTile
				label="Duration"
				value={ms == null ? "—" : formatDuration(ms)}
				caption={steps.length ? `${steps.length} tasks` : "no trace"}
			/>
			<MetricTile
				label="Retries"
				value={retried.length}
				caption={retried.length ? retried[0].taskKey : "none"}
			/>
			<MetricTile label="Lanes" value="—" caption="not reported" />
			<MetricTile
				label="Cost"
				value={tokensOf(steps) ? "—" : "$0.00"}
				caption={tokensOf(steps) ? "tokens only" : "no llm"}
			/>
		</MetricGrid>
	);
}

/**
 * The Gantt — the run's own clock, not a step list (SR14). It reads the trace
 * unchanged: `task_key` · `status` · `started_at` · `finished_at` are the
 * fields the engine already records, so wiring a run to it is a rename rather
 * than a transform (SR21).
 */
function RunPerformance({
	run,
	steps,
	pruned,
	live,
	selected,
	onSelect,
}: {
	run: ImportRunResponse;
	steps: ThinkingStep[];
	pruned: boolean;
	live: boolean;
	selected: string | null;
	onSelect: (key: string) => void;
}) {
	const origin = run.started_at ?? run.created_at;

	const tasks: TaskGanttTask[] = useMemo(
		() =>
			steps.map((s) => ({
				key: s.taskKey,
				label: s.label || s.taskKey,
				status: s.status as TaskGanttStatus,
				startedAt: s.startedAt,
				finishedAt: s.finishedAt,
				// The one-liner the step already writes — what the Task said.
				log: s.detail || undefined,
				result: s.output,
				error: s.error
					? {
							code: s.error.cls,
							message: s.error.message,
							detail: s.error.cause,
						}
					: undefined,
			})),
		[steps],
	);

	if (pruned) {
		return (
			<p className="mt-1.5 text-sm text-muted-foreground">
				This run's trace has been pruned. Its counts and its log stay on the
				run.
			</p>
		);
	}
	if (!tasks.length) {
		return (
			<p className="mt-1.5 text-sm text-muted-foreground">
				{run.kind === "bulk"
					? "A bulk load walks no plan, so there are no Tasks to time."
					: "No Tasks recorded for this run."}
			</p>
		);
	}

	return (
		<TaskGantt
			className="mt-1.5"
			tasks={tasks}
			origin={origin ?? undefined}
			density="compact"
			labelWidth={112}
			// A run in flight draws a now line and an axis that has not decided
			// its own length yet — the same component with two more props (SR16).
			nowMs={live ? Date.now() : undefined}
			openEnded={live}
			selectedKey={selected}
			onSelectTask={onSelect}
		/>
	);
}

/**
 * `1 retried · 1 never ran` while the chart is up; `slowest import_dataset ·
 * 3.4s` once it has folded, so the band still answers *where did the time go*
 * in one line rather than going silent (C5).
 */
function performanceAside(steps: ThinkingStep[], selected: string | null) {
	if (selected) {
		const slowest = [...steps]
			.map((t) => [t, durationMs(t.startedAt, t.finishedAt) ?? -1] as const)
			.sort((a, b) => b[1] - a[1])[0];
		if (!slowest || slowest[1] < 0) return undefined;
		return `slowest ${slowest[0].taskKey} · ${formatDuration(slowest[1])}`;
	}
	const retried = steps.filter((t) => t.attempt > 1).length;
	const never = steps.filter((t) => t.status === "stopped").length;
	const parts = [
		retried ? `${retried} retried` : null,
		never ? `${never} never ran` : null,
	].filter(Boolean);
	return parts.length ? parts.join(" · ") : undefined;
}

/**
 * What the run *saw*. The steps say what it did; both are needed (IW9).
 *
 * Narrowing is two chips, not a form: the Task (set here or by picking a Gantt
 * row) and the level. A line whose `task_key` is null belongs to the run rather
 * than to any one Task, so it is hidden while a Task filter is on — it is not
 * that Task's line.
 */
function RunLog({
	lines,
	task,
	onTask,
	level,
	onLevel,
	live,
	taskKeys,
}: {
	lines: LogLine[];
	task: string | null;
	onTask: (t: string | null) => void;
	level: string | null;
	onLevel: (l: string | null) => void;
	live: boolean;
	taskKeys: string[];
}) {
	const levels = useMemo(
		() => [...new Set(lines.map((l) => l.level))].sort(),
		[lines],
	);
	const visible = lines.filter(
		(l) => (!task || l.task_key === task) && (!level || l.level === level),
	);
	const origin = lines[0] ? new Date(lines[0].ts).getTime() : 0;

	return (
		<div className="flex min-h-0 flex-1 flex-col p-3 pt-2">
			<Eyebrow
				aside={
					visible.length === lines.length
						? `${lines.length} lines`
						: `${visible.length} of ${lines.length} lines`
				}
			>
				Log
			</Eyebrow>

			<div className="mt-1.5 flex shrink-0 flex-wrap items-center gap-1">
				<Chip active={!task} onClick={() => onTask(null)}>
					All tasks
				</Chip>
				{task && !taskKeys.includes(task) ? (
					<Chip active onClick={() => onTask(null)}>
						{task}
					</Chip>
				) : null}
				{task && taskKeys.includes(task) ? (
					<Chip active onClick={() => onTask(null)}>
						task {task}
					</Chip>
				) : null}
				<Chip active={!level} onClick={() => onLevel(null)}>
					All levels
				</Chip>
				{levels.map((l) => (
					<Chip key={l} active={level === l} onClick={() => onLevel(l)}>
						{l}
					</Chip>
				))}
				{live ? (
					<span className="ml-auto text-meta text-success">tail · live</span>
				) : null}
			</div>

			<div className="mt-1.5 min-h-0 flex-1 overflow-auto">
				{visible.length === 0 ? (
					<p className="text-sm text-muted-foreground">
						{task ? `${task} printed nothing.` : "This run printed nothing."}
					</p>
				) : (
					<Terminal columnTemplate="3.5rem 3rem 1fr">
						{visible.map((l, i) => (
							<TerminalLine
								key={`${l.ts}-${i}`}
								kind="output"
								columns={[
									<span key="t" className="tabular-nums text-muted-foreground">
										{stamp(l.ts, origin)}
									</span>,
									<span
										key="l"
										className={cn(
											"uppercase",
											l.level === "error" && "text-destructive",
											l.level === "warn" && "text-warning",
										)}
									>
										{l.level}
									</span>,
									<span key="m" className="min-w-0">
										{l.task_key ? (
											<button
												type="button"
												onClick={() => onTask(l.task_key)}
												className="mr-1.5 text-muted-foreground hover:text-foreground"
											>
												{l.task_key}
											</button>
										) : null}
										{l.message}
									</span>,
								]}
							/>
						))}
					</Terminal>
				)}
			</div>
		</div>
	);
}

function Chip({
	active,
	onClick,
	children,
}: {
	active?: boolean;
	onClick: () => void;
	children: React.ReactNode;
}) {
	return (
		<button
			type="button"
			onClick={onClick}
			className={cn(
				"rounded border px-1.5 py-0.5 text-meta",
				active
					? "border-primary/30 bg-primary/10 text-primary"
					: "border-border text-muted-foreground hover:text-foreground",
			)}
		>
			{children}
		</button>
	);
}

/** `02.10` — seconds into the run, which is how a log is read against a Gantt. */
function stamp(ts: string, origin: number): string {
	const ms = new Date(ts).getTime() - origin;
	if (!Number.isFinite(ms) || ms < 0) return "";
	return (ms / 1000).toFixed(2).padStart(5, "0");
}

function durationMs(
	from: string | Date | null | undefined,
	to: string | Date | null | undefined,
): number | null {
	if (!from) return null;
	const a = new Date(from).getTime();
	const b = to ? new Date(to).getTime() : Date.now();
	return Number.isFinite(a) && Number.isFinite(b) ? b - a : null;
}

function tokensOf(steps: ThinkingStep[]): number {
	return steps.reduce((n, s) => n + (s.tokensIn ?? 0) + (s.tokensOut ?? 0), 0);
}
