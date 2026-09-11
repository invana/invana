/**
 * Datasets — what landed, what it was checked against, and what was not written.
 *
 * The hi-fi (`Datasets · what landed`) puts three blocks under the selected
 * dataset, and the order is the argument:
 *
 * 1. **Validated against** `NewsArticles @ v3` — a count with no version behind
 *    it is a number nobody can check (IW5).
 * 2. **What landed** — per type, so "12,480 Article" is readable without a query.
 * 3. **Last import** — the outcome, the run, and *"7 records failed validation and
 *    were reported, not written"*, because a silent rejection is the one outcome
 *    this module refuses (BD4).
 *
 * Nothing here writes (IW3). Import is CLI and API only — a load is a scripted,
 * repeatable act, not a click (BD6) — and the status bar says so rather than
 * leaving a person hunting for an upload button.
 */

import {
	useDatasetJobsQuery,
	useDatasetsQuery,
	useImportReportQuery,
} from "@/hooks/queries/useDatasets";
import { StepList } from "@/pages/graphs-detail/features/ask/assistant/SessionSteps";
import { ListPanelChrome } from "@/pages/graphs-detail/shared/ListPanel";
import { WorkRow } from "@/pages/graphs-detail/shared/WorkRow";
import type { Tone } from "@/pages/graphs-detail/shared/statusTone";
import { thinkingsApi } from "@/services/api/thinkings";
import type {
	DatasetSummary,
	ImportJobSummary,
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
	Spinner,
} from "@invana/ui";
import { useQuery } from "@tanstack/react-query";
import { Layers } from "lucide-react";

interface Props {
	username: string;
	graphSlug: string;
	onClose?: () => void;
	selectedDatasetId: string | null;
	onSelectDataset: (id: string | null) => void;
	/** Opens the run's trace — the same step card an answer uses (BD8). */
	onOpenRun?: (thinkingId: string) => void;
}

export function DatasetsPanel({
	username,
	graphSlug,
	onClose,
	selectedDatasetId,
	onSelectDataset,
	onOpenRun,
}: Props) {
	const datasets = useDatasetsQuery(username, graphSlug);
	const items = datasets.data ?? [];
	const selected = items.find((d) => d.id === selectedDatasetId) ?? null;

	return (
		<ListPanelChrome
			title={
				selected ? (
					<Breadcrumb>
						<BreadcrumbList className="gap-1 font-semibold sm:gap-1">
							<BreadcrumbItem>Datasets</BreadcrumbItem>
							<BreadcrumbSeparator />
							<BreadcrumbItem className="min-w-0">
								<BreadcrumbPage className="truncate font-semibold">
									{selected.name}
								</BreadcrumbPage>
							</BreadcrumbItem>
						</BreadcrumbList>
					</Breadcrumb>
				) : (
					"Datasets"
				)
			}
			icon={Layers}
			onRefresh={() => datasets.refetch()}
			isRefreshing={datasets.isFetching}
			searchable={selected === null}
			searchLabel="Search datasets"
			listControls={selected === null}
			onClose={onClose}
		>
			{({ search }) => {
				if (selected) {
					return (
						<DatasetDetail
							username={username}
							graphSlug={graphSlug}
							dataset={selected}
							onBack={() => onSelectDataset(null)}
							onOpenRun={onOpenRun}
						/>
					);
				}

				const rows = items.filter((d) =>
					d.name.toLowerCase().includes(search.toLowerCase()),
				);
				return (
					<div className="flex h-full min-h-0 flex-col">
						<div className="flex-1 overflow-y-auto">
							{datasets.isLoading ? (
								<div className="p-4">
									<Spinner />
								</div>
							) : rows.length === 0 ? (
								<p className="p-4 text-sm text-muted-foreground">
									Nothing imported yet. Invana is the destination — whatever
									already extracts your data writes a folder, then calls{" "}
									<code className="font-mono text-xs">
										invana datasets import --model &lt;name&gt;
									</code>
									.
								</p>
							) : (
								rows.map((dataset) => (
									<WorkRow
										key={dataset.id}
										onClick={() => onSelectDataset(dataset.id)}
										tone={toneFor(dataset.latest_status)}
										title={dataset.name}
										subtitle={
											<span className="truncate">
												{dataset.model_name ?? "no model"} ·{" "}
												{typeSummary(dataset.record_counts)}
											</span>
										}
									/>
								))
							)}
						</div>
						<PanelStatusBar
							left={<StatusCrumb active>{items.length} datasets</StatusCrumb>}
							right="import is CLI-only"
						/>
					</div>
				);
			}}
		</ListPanelChrome>
	);
}

function DatasetDetail({
	username,
	graphSlug,
	dataset,
	onBack,
	onOpenRun,
}: {
	username: string;
	graphSlug: string;
	dataset: DatasetSummary;
	onBack: () => void;
	onOpenRun?: (thinkingId: string) => void;
}) {
	const jobs = useDatasetJobsQuery(username, graphSlug, dataset.id);
	const runs = jobs.data ?? [];
	const last = runs[0] ?? null;
	const report = useImportReportQuery(
		username,
		graphSlug,
		dataset.id,
		last?.id,
	);

	const nodes = Object.entries(dataset.record_counts.nodes ?? {});
	const edges = Object.entries(dataset.record_counts.edges ?? {});

	return (
		<div className="flex h-full min-h-0 flex-col">
			<div className="flex items-center gap-2 border-b px-3 py-1.5">
				<button
					type="button"
					onClick={onBack}
					className="shrink-0 text-sm text-muted-foreground hover:text-foreground"
				>
					← Datasets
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
							<span className="block text-xs text-muted-foreground">
								the model was authored first; the import checked the records
								against it
							</span>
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

				{last?.thinking_id ? (
					<PanelSection title="The run" hint="dataset-import@1">
						{/* An import is a thinking, so this is the same card an answer
						    uses — Studio grows no second run UI (BD8). */}
						<RunTrace
							username={username}
							graphSlug={graphSlug}
							thinkingId={last.thinking_id}
						/>
					</PanelSection>
				) : null}

				<PanelSection title="Last import">
					{jobs.isLoading ? (
						<Spinner />
					) : !last ? (
						<p className="text-sm text-muted-foreground">
							No runs yet. Run{" "}
							<code className="font-mono text-xs">
								invana datasets import --graph {username}/{graphSlug} --model{" "}
								{dataset.model_name ?? "&lt;model&gt;"} --name {dataset.name}{" "}
								--path &lt;folder&gt;
							</code>
							.
						</p>
					) : (
						<RunSummary
							run={last}
							reported={report.data?.reported ?? last.error_count}
							onOpenRun={onOpenRun}
						/>
					)}
				</PanelSection>

				{report.data?.groups.length ? (
					<PanelSection
						title="Reported"
						hint={`${report.data.reported} records`}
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
							Reported, not written. A rejected record never lands as a partial
							row, and never disappears without a reason.
						</p>
					</PanelSection>
				) : null}
			</div>

			<PanelStatusBar
				left={<StatusCrumb active>{dataset.name}</StatusCrumb>}
				middle={[
					<StatusCount key="runs">{runs.length} runs</StatusCount>,
					...(last?.error_count
						? [
								<StatusCount key="reported" tone="warning">
									{last.error_count} reported
								</StatusCount>,
							]
						: []),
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

function RunSummary({
	run,
	reported,
	onOpenRun,
}: {
	run: ImportJobSummary;
	reported: number;
	onOpenRun?: (thinkingId: string) => void;
}) {
	const seconds =
		run.started_at && run.finished_at
			? (new Date(run.finished_at).getTime() -
					new Date(run.started_at).getTime()) /
				1000
			: null;
	return (
		<div className="space-y-1 text-sm">
			<p>
				<span
					className={
						run.status === "failed"
							? "font-medium text-destructive"
							: run.status === "succeeded"
								? "font-medium text-success"
								: "font-medium"
					}
				>
					{run.status}
				</span>
				<span className="text-muted-foreground">
					{" "}
					· {run.records_processed.toLocaleString()} of{" "}
					{run.records_total.toLocaleString()} written
					{seconds !== null ? ` · ${seconds.toFixed(1)} s` : ""}
				</span>
			</p>
			{reported > 0 ? (
				<p className="text-warning">
					{reported.toLocaleString()} records failed validation and were
					reported, not written.
				</p>
			) : null}
			{run.thinking_id ? (
				<button
					type="button"
					disabled={!onOpenRun}
					onClick={() => onOpenRun?.(run.thinking_id as string)}
					className="font-mono text-xs text-muted-foreground"
				>
					run {run.thinking_id.slice(0, 8)}
				</button>
			) : null}
		</div>
	);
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

/** An import run's status, in the shared vocabulary (statusTone.ts). */
function toneFor(status: string | null): Tone {
	if (status === "failed") return "error";
	if (status === "running") return "running";
	if (status === "succeeded") return "success";
	return "muted";
}
