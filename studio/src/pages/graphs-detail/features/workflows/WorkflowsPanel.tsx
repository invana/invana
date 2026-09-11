/**
 * The workflow library (docs/for-developers/modules/agents/spec.md, journey J6).
 *
 * **Read-only, and it says so.** Authoring a workflow is out of MVP — a spec
 * drives dispatch, so authoring is an execution surface and needs its own
 * threat model. The status bar states that rather than leaving a user to
 * discover it by clicking; a canvas is not a loophole in a threat model
 * (docs/for-developers/modules/explore/features/selection-and-the-panel.md).
 *
 * The step detail is where the design earns itself. Every value is a statement,
 * not a disabled input — and a pin is drawn as a **count**, never as a claim,
 * because a pin lives on one agent's envelope while a library entry is used by
 * N (docs/for-developers/modules/explore/features/selection-and-the-panel.md). The `pinned by` row of agent chips is the precise answer, and
 * it is plural by construction (D3); there is no `Open envelope ›` link,
 * because "which of the N?" has no honest default (D4).
 */

import { useWorkflowQuery, useWorkflowsQuery } from "@/hooks/queries/useWork";
import { PromoteDialog } from "@/pages/graphs-detail/features/workflows/PromoteDialog";
import {
	AgentChipRow,
	DetailBlock,
	DetailPlaceholder,
	DetailProse,
	DetailStatus,
} from "@/pages/graphs-detail/shared/DetailRows";
import { ListPanelChrome } from "@/pages/graphs-detail/shared/ListPanel";
import { WorkRow } from "@/pages/graphs-detail/shared/WorkRow";
import type { WorkflowDagNode, WorkflowDetail } from "@/types/work";
import { FilterSelect } from "@/ui/FilterSelect";
import { PanelStatusBar, StatusCrumb } from "@/ui/PanelStatusBar";
import {
	Breadcrumb,
	BreadcrumbItem,
	BreadcrumbList,
	BreadcrumbPage,
	BreadcrumbSeparator,
	Button,
	CardFooter,
	FilterBar,
	PropertyRow,
	Spinner,
} from "@invana/ui";
import {
	ArrowUpFromLine,
	Download,
	Workflow as WorkflowIcon,
} from "lucide-react";
import { useState } from "react";

const SOURCE_OPTIONS = ["seeded", "promoted", "candidate"].map((value) => ({
	value,
	label: value,
}));

const KIND_OPTIONS = ["nl", "ql"].map((value) => ({ value, label: value }));

interface Props {
	username: string;
	graphSlug: string;
	onClose?: () => void;
	selectedKey: string | null;
	onSelectKey: (key: string | null) => void;
	/** The step selected on the DAG — the panel's detail swaps to it (D1). */
	selectedStepId: string | null;
	/** Open the workflow as a canvas tab (`kind = workflow`). */
	onOpenCanvas?: (key: string) => void;
	/** The agent chips *are* the way out (D4). */
	onOpenAgent?: (agentId: string) => void;
	exportUrl?: (key: string) => string;
}

export function WorkflowsPanel({
	username,
	graphSlug,
	onClose,
	selectedKey,
	onSelectKey,
	selectedStepId,
	onOpenCanvas,
	onOpenAgent,
	exportUrl,
}: Props) {
	const [promoting, setPromoting] = useState(false);
	const [sourceFilter, setSourceFilter] = useState("");
	const [kindFilter, setKindFilter] = useState("");
	const list = useWorkflowsQuery(username, graphSlug);
	const detail = useWorkflowQuery(
		username,
		graphSlug,
		selectedKey ?? undefined,
	);

	const items = list.data?.items ?? [];
	const step = detail.data?.nodes.find((n) => n.id === selectedStepId) ?? null;

	return (
		<>
			<ListPanelChrome
				title={
					detail.data ? (
						<Breadcrumb>
							<BreadcrumbList className="gap-1 font-semibold sm:gap-1">
								<BreadcrumbItem>Workflows</BreadcrumbItem>
								<BreadcrumbSeparator />
								<BreadcrumbItem className="min-w-0">
									<BreadcrumbPage className="truncate font-semibold">{`${detail.data.key}@${detail.data.version}`}</BreadcrumbPage>
								</BreadcrumbItem>
							</BreadcrumbList>
						</Breadcrumb>
					) : (
						"Workflows"
					)
				}
				icon={WorkflowIcon}
				onRefresh={() => list.refetch()}
				isRefreshing={list.isFetching}
				searchable
				searchLabel="Search workflows"
				onClose={onClose}
			>
				{({ search }) => {
					const rows = items.filter(
						(w) =>
							w.key.toLowerCase().includes(search.toLowerCase()) &&
							(!sourceFilter || w.source === sourceFilter) &&
							// A workflow's kind is the intent family it matches — `nl-compare`
							// is an NL entry, `ql` a query-language one. It is derived from
							// the key rather than stored, because the key is the contract.
							(!kindFilter || w.key.split("-")[0] === kindFilter),
					);
					const candidates = items.filter(
						(w) => w.source === "candidate",
					).length;
					return (
						<div className="flex h-full min-h-0 flex-col">
							<FilterBar
								summary={`${rows.length} workflow${rows.length === 1 ? "" : "s"}`}
							>
								<FilterSelect
									label="kind"
									value={kindFilter}
									options={KIND_OPTIONS}
									onChange={setKindFilter}
								/>
								<FilterSelect
									label="status"
									value={sourceFilter}
									options={SOURCE_OPTIONS}
									onChange={setSourceFilter}
								/>
							</FilterBar>

							<div className="flex-1 overflow-y-auto">
								{list.isLoading ? (
									<div className="p-4">
										<Spinner />
									</div>
								) : rows.length === 0 ? (
									<p className="p-4 text-sm text-muted-foreground">
										{items.length
											? "No workflow matches those filters."
											: "No workflows in this graph yet."}
									</p>
								) : (
									rows.map((workflow) => (
										<WorkRow
											key={workflow.id}
											active={workflow.key === selectedKey}
											onClick={() =>
												onSelectKey(
													workflow.key === selectedKey ? null : workflow.key,
												)
											}
											// A candidate is a plan that served but nobody has
											// promoted; drawing it quiet keeps the library's own
											// entries the ones a reader reaches for first.
											tone={workflow.source === "seeded" ? "info" : "muted"}
											title={
												<span className="font-mono">
													{workflow.key}@{workflow.version}
												</span>
											}
											// Only a non-seeded entry earns a badge: labelling every
											// row `seeded` would make the column noise.
											status={
												workflow.source === "seeded"
													? undefined
													: workflow.source
											}
											statusTone={
												workflow.source === "promoted" ? "success" : "warning"
											}
											subtitle={
												<span className="truncate">
													{workflow.source} · {workflow.step_count} step
													{workflow.step_count === 1 ? "" : "s"} · used by{" "}
													{workflow.used_by.length} agent
													{workflow.used_by.length === 1 ? "" : "s"}
													{/* Served is the reason to prefer one entry over
												    another, so it belongs on the row — but only once
												    something has been verified. */}
													{workflow.served_rate !== null
														? ` · served ${Math.round(workflow.served_rate * 100)}%`
														: ""}
												</span>
											}
										/>
									))
								)}
							</div>

							{step && detail.data ? (
								<StepDetail
									step={step}
									workflow={detail.data}
									onOpenAgent={onOpenAgent}
								/>
							) : detail.data ? (
								<WorkflowDetailBlock
									workflow={detail.data}
									onOpenCanvas={onOpenCanvas}
									onOpenAgent={onOpenAgent}
								/>
							) : (
								<DetailPlaceholder hint="Pick a workflow to see what it does, which agents use it, and how its steps feed each other." />
							)}

							<CardFooter className="shrink-0 flex-wrap gap-2 border-t">
								<Button
									size="sm"
									title="Turn a plan that served into a reusable entry — the only write this library takes"
									onClick={() => setPromoting(true)}
								>
									<ArrowUpFromLine /> Promote a plan…
								</Button>
								{exportUrl && detail.data ? (
									<Button
										size="sm"
										variant="outline"
										onClick={() => {
											window.open(
												exportUrl(detail.data.key),
												"_blank",
												"noopener",
											);
										}}
									>
										<Download /> Export YAML
									</Button>
								) : null}
							</CardFooter>

							{/* Stating the deferral is the design, not an apology for it. */}
							<PanelStatusBar
								left={
									<>
										<StatusCrumb active>Library</StatusCrumb>
										<StatusCrumb
											onClick={
												candidates
													? () => setSourceFilter("candidate")
													: undefined
											}
										>
											Candidates ({candidates})
										</StatusCrumb>
									</>
								}
								middle={[
									`${items.length} workflow${items.length === 1 ? "" : "s"}`,
								]}
								right={`authoring: ${list.data?.authoring ?? "post-MVP"}`}
							/>
						</div>
					);
				}}
			</ListPanelChrome>
			<PromoteDialog
				username={username}
				graphSlug={graphSlug}
				open={promoting}
				onOpenChange={setPromoting}
				// Land on what you just made: the new entry is selected, and its DAG
				// opens, so a promotion ends by showing the thing it created.
				onPromoted={(key) => {
					onSelectKey(key);
					onOpenCanvas?.(key);
				}}
			/>
		</>
	);
}

function WorkflowDetailBlock({
	workflow,
	onOpenCanvas,
	onOpenAgent,
}: {
	workflow: WorkflowDetail;
	onOpenCanvas?: (key: string) => void;
	onOpenAgent?: (id: string) => void;
}) {
	const params = Object.keys(
		(workflow.spec as { params?: Record<string, unknown> }).params ?? {},
	);
	// The key's prefix is the family (`nl-compare` → `nl`); the intents are what
	// the planner matches on. Two different facts, so two rows rather than one
	// comma-joined line that hides which is which.
	const kind = workflow.key.split("-")[0];
	return (
		<DetailBlock
			title={
				<span className="flex items-center gap-2">
					<span className="font-mono">
						{workflow.key}@{workflow.version}
					</span>
					<DetailStatus
						tone={workflow.source === "seeded" ? "muted" : "success"}
					>
						{workflow.source}
					</DetailStatus>
				</span>
			}
			subtitle={
				<>
					v{workflow.version}
					{workflow.last_run_at
						? ` · ${new Date(workflow.last_run_at).toLocaleDateString()}`
						: ""}
					{workflow.description ? ` — ${workflow.description}` : ""}
				</>
			}
		>
			<PropertyRow label="matches" mono>
				intent: {workflow.intents.join(" · ") || "any"}
				<br />
				kind: {kind}
			</PropertyRow>
			{params.length ? (
				<PropertyRow label="params" mono>
					{params.join(" · ")}
				</PropertyRow>
			) : null}
			<PropertyRow label="used by">
				<AgentChipRow agents={workflow.used_by} onOpen={onOpenAgent} />
			</PropertyRow>
			{/* The steps in the order the interpreter walks them. The canvas draws
			    the *partial* order — what waits on what — and these two answer
			    different questions, so the panel keeps the list. */}
			<PropertyRow label={`steps (${workflow.nodes.length})`}>
				<ol className="space-y-0.5">
					{workflow.nodes.map((node, index) => (
						<li key={node.id} className="flex gap-2">
							<span className="w-4 shrink-0 text-right text-muted-foreground">
								{index + 1}
							</span>
							<span className="min-w-0">
								{node.label}{" "}
								<span className="font-mono text-muted-foreground">
									{node.task}
								</span>
								{node.pinned.length ? (
									<span className="text-muted-foreground">
										{" · "}
										{node.pinned_by_count > 1
											? `pinned by ${node.pinned_by_count}`
											: "pinned"}
									</span>
								) : null}
							</span>
						</li>
					))}
				</ol>
			</PropertyRow>
			<PropertyRow label="runs">
				{workflow.runs ? (
					<>
						{workflow.runs}
						{workflow.served_rate === null ? (
							<DetailProse>none verified yet</DetailProse>
						) : (
							<>
								{" · "}
								served {Math.round(workflow.served_rate * 100)}%
							</>
						)}
						{workflow.last_run_at ? (
							<DetailProse>
								last {new Date(workflow.last_run_at).toLocaleDateString()}
							</DetailProse>
						) : null}
					</>
				) : (
					<span className="text-muted-foreground">never run</span>
				)}
			</PropertyRow>
			{workflow.promoted_from_thinking_id ? (
				<PropertyRow label="source">
					<DetailProse>promoted from a plan that served</DetailProse>
				</PropertyRow>
			) : null}
			{onOpenCanvas ? (
				<Button
					size="sm"
					variant="outline"
					className="mt-2.5 h-7 text-sm"
					onClick={() => onOpenCanvas(workflow.key)}
				>
					Draw the DAG
				</Button>
			) : null}
		</DetailBlock>
	);
}

/**
 * The selected step. Nothing here is editable, and the affordance for that
 * lives in the *container* — bare mono values on labelled rows — rather than in
 * a greyed-out state (docs/for-developers/modules/explore/features/selection-and-the-panel.md).
 */
function StepDetail({
	step,
	workflow,
	onOpenAgent,
}: {
	step: WorkflowDagNode;
	workflow: WorkflowDetail;
	onOpenAgent?: (id: string) => void;
}) {
	const requiredBy = workflow.edges.filter(
		(e) => e.target === step.id && e.kind === "order",
	);
	const feeds = workflow.edges.filter(
		(e) => e.source === step.id && e.kind === "binding",
	);
	const consumes = workflow.edges.filter(
		(e) => e.target === step.id && e.kind === "binding",
	);

	return (
		<DetailBlock
			title={step.label}
			subtitle={`${workflow.key}@${workflow.version}`}
		>
			<PropertyRow label="task">
				<DetailStatus>{step.task}</DetailStatus>
			</PropertyRow>
			{requiredBy.length ? (
				<PropertyRow label="after" mono>
					{requiredBy.map((e) => e.source).join(", ")}
					<DetailProse>runs first — required order</DetailProse>
				</PropertyRow>
			) : (
				<PropertyRow label="after">
					nothing
					<DetailProse>the first step</DetailProse>
				</PropertyRow>
			)}
			{consumes.length ? (
				<PropertyRow label="consumes" mono>
					{consumes.map((e) => e.label).join(" · ")}
				</PropertyRow>
			) : null}
			{feeds.length ? (
				<PropertyRow label="feeds" mono>
					{feeds.map((e) => `${e.target} (${e.label})`).join(" · ")}
				</PropertyRow>
			) : null}
			{Object.keys(step.args).length ? (
				<PropertyRow label="args" mono>
					{Object.entries(step.args).map(([k, v]) => (
						<div key={k}>
							{k}: {String(v)}
							{step.pinned.includes(k) ? (
								<>
									{" "}
									{/* A **count**, never a claim — see the module note. */}
									<DetailStatus>
										{step.pinned_by_count > 1
											? `pinned by ${step.pinned_by_count}`
											: "pinned"}
									</DetailStatus>
								</>
							) : null}
						</div>
					))}
				</PropertyRow>
			) : null}
			{step.pinned_by.length ? (
				<PropertyRow label="pinned by">
					<AgentChipRow agents={step.pinned_by} onOpen={onOpenAgent} />
					<div className="mt-1 text-muted-foreground">
						a pin lives on an agent's envelope, which is where it changes
					</div>
				</PropertyRow>
			) : null}
		</DetailBlock>
	);
}
