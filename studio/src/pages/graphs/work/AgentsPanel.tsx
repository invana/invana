/**
 * The agent roster (RFC-057 J3).
 *
 * *As an Atlas owner, I want to see every agent in this Atlas, who or what
 * created it, and what it has done, so that spawned agents are never
 * invisible.*
 *
 * Two things this panel is careful about:
 *
 * - **Ephemeral agents are hidden, not absent.** A spawned helper exists for
 *   one task and would otherwise grow the roster without bound — but it is
 *   fully present in lineage and in the trace, so the toggle reveals rather
 *   than resurrects.
 * - **Retire names the open tasks before it happens.** A count is not enough
 *   to decide with, so the confirm lists them and offers reassign-or-block.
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
	Button,
	Spinner,
	cn,
} from "@invana/ui";
import { Bot, GitBranch, Pause, Play, Plus, Star } from "lucide-react";
import { useState } from "react";
import {
	useAgentLineageQuery,
	useAgentMutations,
	useAgentsQuery,
	useRetirePreviewQuery,
} from "../../../hooks/queries/useWork";
import type { Agent, AgentEdge } from "../../../types/work";
import { ListPanelChrome, ListRow } from "../explorer/components/ListPanel";
import {
	AgentChipRow,
	DetailBlock,
	DetailPlaceholder,
	DetailProse,
	DetailRow,
	DetailStatus,
} from "./DetailRows";
import { agentTone, humanStatus } from "./statusTone";

interface Props {
	username: string;
	graphSlug: string;
	onClose?: () => void;
	/** The agent whose lineage is on the canvas, and the one the detail shows. */
	selectedAgentId: string | null;
	onSelectAgent: (id: string | null) => void;
	/** An edge selected on the lineage canvas — an *event*, not an agent (D7). */
	selectedEdge?: AgentEdge | null;

	/** Open the lineage as a canvas tab. */
	onOpenLineage?: (agentId: string) => void;
	onNewAgent?: () => void;
}

export function AgentsPanel({
	username,
	graphSlug,
	onClose,
	selectedAgentId,
	onSelectAgent,
	selectedEdge,
	onOpenLineage,
	onNewAgent,
}: Props) {
	const [showEphemeral, setShowEphemeral] = useState(false);
	const [retiring, setRetiring] = useState<Agent | null>(null);

	const query = useAgentsQuery(username, graphSlug, {
		includeEphemeral: showEphemeral,
	});
	const mutations = useAgentMutations(username, graphSlug);
	const preview = useRetirePreviewQuery(
		username,
		graphSlug,
		retiring?.id,
		retiring !== null,
	);
	const lineage = useAgentLineageQuery(
		username,
		graphSlug,
		selectedAgentId ?? undefined,
	);

	const agents = query.data?.items ?? [];
	const defaultId = query.data?.default_agent_id ?? null;
	const selected = agents.find((a) => a.id === selectedAgentId) ?? null;

	return (
		<>
			<ListPanelChrome
				tab={{ value: "agents", label: "Agents", icon: Bot }}
				onRefresh={() => query.refetch()}
				isRefreshing={query.isFetching}
				searchable
				searchLabel="Search agents"
				onClose={onClose}
				leadingActions={
					onNewAgent
						? [
								{
									key: "new",
									name: "New agent",
									icon: Plus,
									onClick: onNewAgent,
								},
							]
						: undefined
				}
			>
				{({ search }) => {
					const rows = agents.filter((a) =>
						a.name.toLowerCase().includes(search.toLowerCase()),
					);
					return (
						<div className="flex h-full min-h-0 flex-col">
							<div className="flex-1 overflow-y-auto">
								{query.isLoading ? (
									<div className="p-4">
										<Spinner />
									</div>
								) : rows.length === 0 ? (
									<p className="p-4 text-xs text-muted-foreground">
										No agents yet. Every Atlas is seeded with Explorer, Query
										and Modeller — try refreshing.
									</p>
								) : (
									rows.map((agent) => (
										<ListRow
											key={agent.id}
											active={agent.id === selectedAgentId}
											onClick={() =>
												onSelectAgent(
													agent.id === selectedAgentId ? null : agent.id,
												)
											}
											title={
												<span className="flex items-center gap-1.5">
													{agent.name}
													{agent.id === defaultId ? (
														<Star
															className="h-3 w-3 fill-primary text-primary"
															aria-label="Atlas default agent"
														/>
													) : null}
												</span>
											}
											subtitle={
												<span className="flex items-center gap-1.5">
													<span>{agent.kind}</span>
													{agent.parent_agent_id ? (
														<span>
															· spawned by{" "}
															{agents.find(
																(p) => p.id === agent.parent_agent_id,
															)?.name ?? "an agent"}
														</span>
													) : null}
												</span>
											}
											leading={<StatusDot status={agent.status} />}
											actions={
												<div className="flex items-center gap-0.5">
													{onOpenLineage ? (
														<Button
															variant="ghost"
															size="icon"
															className="h-6 w-6"
															title="Draw the lineage"
															onClick={(e) => {
																e.stopPropagation();
																onOpenLineage(agent.id);
															}}
														>
															<GitBranch className="h-3.5 w-3.5" />
														</Button>
													) : null}
													<Button
														variant="ghost"
														size="icon"
														className="h-6 w-6"
														title={
															agent.status === "paused" ? "Resume" : "Pause"
														}
														onClick={(e) => {
															e.stopPropagation();
															(agent.status === "paused"
																? mutations.resume
																: mutations.pause
															).mutate(agent.id);
														}}
													>
														{agent.status === "paused" ? (
															<Play className="h-3.5 w-3.5" />
														) : (
															<Pause className="h-3.5 w-3.5" />
														)}
													</Button>
												</div>
											}
										/>
									))
								)}
							</div>

							<label className="flex items-center gap-2 border-t px-3 py-1.5 text-[11px] text-muted-foreground">
								<input
									type="checkbox"
									checked={showEphemeral}
									onChange={(e) => setShowEphemeral(e.target.checked)}
								/>
								Show spawned helpers
								<span className="ml-auto">
									{agents.length} agent{agents.length === 1 ? "" : "s"}
								</span>
							</label>

							{selectedEdge ? (
								<EdgeDetail edge={selectedEdge} />
							) : selected ? (
								<AgentDetail
									agent={selected}
									isDefault={selected.id === defaultId}
									lineageCount={lineage.data?.nodes.length ?? 0}
									onSetDefault={() => mutations.setDefault.mutate(selected.id)}
									onRetire={() => setRetiring(selected)}
								/>
							) : (
								<DetailPlaceholder hint="Pick an agent to see its brief, envelope and bounds — or open its lineage on the canvas." />
							)}
						</div>
					);
				}}
			</ListPanelChrome>

			<AlertDialog
				open={retiring !== null}
				onOpenChange={(open) => !open && setRetiring(null)}
			>
				<AlertDialogContent>
					<AlertDialogHeader>
						<AlertDialogTitle>Retire {retiring?.name}?</AlertDialogTitle>
						<AlertDialogDescription asChild>
							<div className="space-y-2 text-sm">
								<p>
									Retiring is not deleting — the row stays so lineage and every
									trace entry still read by name.
								</p>
								{preview.data?.open_task_titles.length ? (
									<div>
										<p className="font-medium text-foreground">
											{preview.data.open_task_titles.length} open task
											{preview.data.open_task_titles.length === 1 ? "" : "s"}{" "}
											will be blocked:
										</p>
										<ul className="mt-1 list-disc pl-5 text-muted-foreground">
											{preview.data.open_task_titles.map((t) => (
												<li key={t}>{t}</li>
											))}
										</ul>
									</div>
								) : (
									<p className="text-muted-foreground">No open tasks.</p>
								)}
							</div>
						</AlertDialogDescription>
					</AlertDialogHeader>
					<AlertDialogFooter>
						<AlertDialogCancel>Cancel</AlertDialogCancel>
						<AlertDialogAction
							onClick={() => {
								if (retiring) mutations.retire.mutate({ id: retiring.id });
								setRetiring(null);
							}}
						>
							Retire
						</AlertDialogAction>
					</AlertDialogFooter>
				</AlertDialogContent>
			</AlertDialog>
		</>
	);
}

function StatusDot({ status }: { status: string }) {
	const tone = agentTone(status);
	const fill: Record<string, string> = {
		success: "bg-emerald-500",
		warning: "bg-amber-500",
		muted: "bg-muted-foreground/40",
		primary: "bg-primary",
		danger: "bg-destructive",
	};
	return (
		<span
			className={cn("h-2 w-2 shrink-0 rounded-full", fill[tone])}
			title={humanStatus(status)}
		/>
	);
}

function AgentDetail({
	agent,
	isDefault,
	lineageCount,
	onSetDefault,
	onRetire,
}: {
	agent: Agent;
	isDefault: boolean;
	lineageCount: number;
	onSetDefault: () => void;
	onRetire: () => void;
}) {
	const spec = agent.workflow_spec as {
		allow?: string[];
		pins?: Record<string, Record<string, unknown>>;
		templates?: string[];
		entry?: string;
	};
	const budget = agent.budget ?? {};
	const policy = agent.policy ?? {};

	return (
		<DetailBlock title={agent.name} subtitle={agent.description || undefined}>
			<DetailRow label="status">
				<DetailStatus tone={agentTone(agent.status)}>
					{humanStatus(agent.status)}
				</DetailStatus>
				{agent.lifetime === "ephemeral" ? (
					<>
						{" "}
						<DetailStatus>ephemeral</DetailStatus>
					</>
				) : null}
				{isDefault ? (
					<DetailProse>the Atlas default for new sessions</DetailProse>
				) : null}
			</DetailRow>
			<DetailRow label="kind">
				<DetailStatus>{agent.kind}</DetailStatus>
				<DetailProse>
					{agent.kind === "seeded"
						? "shipped with Invana"
						: agent.kind === "spawned"
							? "created by another agent"
							: "authored here"}
				</DetailProse>
			</DetailRow>
			{agent.instructions ? (
				<DetailRow label="brief">{agent.instructions}</DetailRow>
			) : null}
			<DetailRow label="plans" mono>
				{spec.entry === "understand" || spec.entry === "plan"
					? "yes — composes a plan per ask"
					: "no — runs a fixed workflow"}
			</DetailRow>
			<DetailRow label="allows" mono>
				{(spec.allow ?? []).join(" · ") || "—"}
			</DetailRow>
			{spec.pins && Object.keys(spec.pins).length ? (
				<DetailRow label="pins" mono>
					{Object.entries(spec.pins).map(([task, args]) => (
						<div key={task}>
							{task}: {Object.keys(args).join(", ")}{" "}
							<DetailStatus>pinned</DetailStatus>
						</div>
					))}
				</DetailRow>
			) : null}
			{spec.templates?.length ? (
				<DetailRow label="workflows" mono>
					{spec.templates.join(" · ")}
				</DetailRow>
			) : null}
			<DetailRow label="budget" mono>
				{Object.entries(budget).length
					? Object.entries(budget)
							.map(([k, v]) => `${k.replace("max_", "")} ${v}`)
							.join(" · ")
					: "defaults"}
			</DetailRow>
			<DetailRow label="policy" mono>
				{policy.can_spawn ? "may spawn agents" : "may not spawn agents"}
				{policy.unattended ? " · runs unattended" : ""}
			</DetailRow>
			{lineageCount > 1 ? (
				<DetailRow label="lineage">
					{lineageCount} node{lineageCount === 1 ? "" : "s"} on the canvas
				</DetailRow>
			) : null}

			<div className="mt-2.5 flex gap-1.5">
				{!isDefault && agent.status === "active" ? (
					<Button
						size="sm"
						variant="outline"
						className="h-6 text-[11px]"
						onClick={onSetDefault}
					>
						Set as default
					</Button>
				) : null}
				{agent.status !== "retired" ? (
					<Button
						size="sm"
						variant="outline"
						className="h-6 text-[11px]"
						onClick={onRetire}
					>
						Retire…
					</Button>
				) : null}
			</div>
		</DetailBlock>
	);
}

/**
 * An edge on a lineage canvas **is an event**, and selecting it is the point of
 * the trace (RFC-059 D7): actor, on behalf of whom, caused by what. Nothing
 * else in Studio shows a single causal hop this directly — the Activity tree
 * shows the shape, this shows the one link.
 */
function EdgeDetail({ edge }: { edge: AgentEdge }) {
	const verbs: Record<string, string> = {
		spawned: "agent.spawn",
		authored: "agent.create",
		assigned: "task.assign",
		delegated_for: "thinking.delegate",
	};
	return (
		<DetailBlock title={verbs[edge.kind] ?? edge.kind} subtitle="one event">
			<DetailRow label="action" mono>
				{verbs[edge.kind] ?? edge.kind}
			</DetailRow>
			<DetailRow label="actor" mono>
				{edge.source}
			</DetailRow>
			<DetailRow label="target" mono>
				{edge.target}
			</DetailRow>
			<DetailRow label="reads as">
				{edge.label}
				<DetailProse>the causal hop, not the whole chain</DetailProse>
			</DetailRow>
		</DetailBlock>
	);
}

export { AgentChipRow };
