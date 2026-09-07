/**
 * The workflow library (RFC-051 § 11.9 D-E, journey J6).
 *
 * **Read-only, and it says so.** Authoring a workflow is out of MVP — a spec
 * drives dispatch, so authoring is an execution surface and needs its own
 * threat model. The status bar states that rather than leaving a user to
 * discover it by clicking; a canvas is not a loophole in a threat model
 * (RFC-059 § 5).
 *
 * The step detail is where the design earns itself. Every value is a statement,
 * not a disabled input — and a pin is drawn as a **count**, never as a claim,
 * because a pin lives on one agent's envelope while a library entry is used by
 * N (RFC-059 D2). The `pinned by` row of agent chips is the precise answer, and
 * it is plural by construction (D3); there is no `Open envelope ›` link,
 * because "which of the N?" has no honest default (D4).
 */

import { Button, Spinner } from "@invana/ui";
import { Workflow as WorkflowIcon } from "lucide-react";
import {
	useWorkflowQuery,
	useWorkflowsQuery,
} from "../../../hooks/queries/useWork";
import type { WorkflowDagNode, WorkflowDetail } from "../../../types/work";
import { ListPanelChrome, ListRow } from "../explorer/components/ListPanel";
import {
	AgentChipRow,
	DetailBlock,
	DetailPlaceholder,
	DetailProse,
	DetailRow,
	DetailStatus,
} from "./DetailRows";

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
	const list = useWorkflowsQuery(username, graphSlug);
	const detail = useWorkflowQuery(
		username,
		graphSlug,
		selectedKey ?? undefined,
	);

	const items = list.data?.items ?? [];
	const step = detail.data?.nodes.find((n) => n.id === selectedStepId) ?? null;

	return (
		<ListPanelChrome
			tab={{ value: "workflows", label: "Workflows", icon: WorkflowIcon }}
			onRefresh={() => list.refetch()}
			isRefreshing={list.isFetching}
			searchable
			searchLabel="Search workflows"
			onClose={onClose}
		>
			{({ search }) => (
				<div className="flex h-full min-h-0 flex-col">
					<div className="flex-1 overflow-y-auto">
						{list.isLoading ? (
							<div className="p-4">
								<Spinner />
							</div>
						) : (
							items
								.filter((w) =>
									w.key.toLowerCase().includes(search.toLowerCase()),
								)
								.map((workflow) => (
									<ListRow
										key={workflow.id}
										active={workflow.key === selectedKey}
										onClick={() =>
											onSelectKey(
												workflow.key === selectedKey ? null : workflow.key,
											)
										}
										title={
											<span className="font-mono text-[12px]">
												{workflow.key}@{workflow.version}
											</span>
										}
										subtitle={
											<span>
												{workflow.source} · {workflow.step_count} step
												{workflow.step_count === 1 ? "" : "s"} · used by{" "}
												{workflow.used_by.length} agent
												{workflow.used_by.length === 1 ? "" : "s"}
											</span>
										}
									/>
								))
						)}
					</div>

					{/* Stating the deferral is the design, not an apology for it. */}
					<div className="border-t px-3 py-1 text-[10.5px] text-muted-foreground">
						authoring: {list.data?.authoring ?? "post-MVP"}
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
							exportUrl={exportUrl}
						/>
					) : (
						<DetailPlaceholder hint="Pick a workflow to see what it does, which agents use it, and how its steps feed each other." />
					)}
				</div>
			)}
		</ListPanelChrome>
	);
}

function WorkflowDetailBlock({
	workflow,
	onOpenCanvas,
	onOpenAgent,
	exportUrl,
}: {
	workflow: WorkflowDetail;
	onOpenCanvas?: (key: string) => void;
	onOpenAgent?: (id: string) => void;
	exportUrl?: (key: string) => string;
}) {
	return (
		<DetailBlock
			title={
				<span className="font-mono">
					{workflow.key}@{workflow.version}
				</span>
			}
			subtitle={workflow.description}
		>
			<DetailRow label="source">
				<DetailStatus>{workflow.source}</DetailStatus>
				{workflow.promoted_from_thinking_id ? (
					<DetailProse>promoted from a plan that served</DetailProse>
				) : null}
			</DetailRow>
			<DetailRow label="serves" mono>
				{workflow.intents.join(" · ") || "—"}
			</DetailRow>
			<DetailRow label="steps" mono>
				{workflow.nodes.map((n) => n.id).join(" → ")}
			</DetailRow>
			<DetailRow label="used by">
				<AgentChipRow agents={workflow.used_by} onOpen={onOpenAgent} />
			</DetailRow>
			<div className="mt-2.5 flex gap-1.5">
				{onOpenCanvas ? (
					<Button
						size="sm"
						variant="outline"
						className="h-6 text-[11px]"
						onClick={() => onOpenCanvas(workflow.key)}
					>
						Draw the DAG
					</Button>
				) : null}
				{exportUrl ? (
					<a
						href={exportUrl(workflow.key)}
						className="inline-flex h-6 items-center rounded-md border px-2 text-[11px] hover:bg-accent"
					>
						Export YAML
					</a>
				) : null}
			</div>
		</DetailBlock>
	);
}

/**
 * The selected step. Nothing here is editable, and the affordance for that
 * lives in the *container* — bare mono values on labelled rows — rather than in
 * a greyed-out state (RFC-059 § 6.1).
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
			<DetailRow label="task">
				<DetailStatus>{step.task}</DetailStatus>
			</DetailRow>
			{requiredBy.length ? (
				<DetailRow label="after" mono>
					{requiredBy.map((e) => e.source).join(", ")}
					<DetailProse>runs first — required order</DetailProse>
				</DetailRow>
			) : (
				<DetailRow label="after">
					nothing
					<DetailProse>the first step</DetailProse>
				</DetailRow>
			)}
			{consumes.length ? (
				<DetailRow label="consumes" mono>
					{consumes.map((e) => e.label).join(" · ")}
				</DetailRow>
			) : null}
			{feeds.length ? (
				<DetailRow label="feeds" mono>
					{feeds.map((e) => `${e.target} (${e.label})`).join(" · ")}
				</DetailRow>
			) : null}
			{Object.keys(step.args).length ? (
				<DetailRow label="args" mono>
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
				</DetailRow>
			) : null}
			{step.pinned_by.length ? (
				<DetailRow label="pinned by">
					<AgentChipRow agents={step.pinned_by} onOpen={onOpenAgent} />
					<div className="mt-1 text-muted-foreground">
						a pin lives on an agent's envelope, which is where it changes
					</div>
				</DetailRow>
			) : null}
		</DetailBlock>
	);
}
