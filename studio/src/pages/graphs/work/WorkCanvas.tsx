/**
 * The four RFC-057 canvas kinds, each adapted onto one {@link DagCanvas}.
 *
 * Every adapter answers the same two questions — what are the columns, and
 * what does an edge mean — and nothing else. Keeping them in one file makes
 * the differences visible: a `plan`'s column is a **wave**, a `workflow`'s is
 * **order**, a `lineage`'s is **causal depth**, and an `envelope` has only two
 * (allowed and disallowed).
 */

import { useMemo } from "react";
import {
	useAgentLineageQuery,
	useAgentsQuery,
	useProjectPlanQuery,
	useWorkflowQuery,
} from "../../../hooks/queries/useWork";
import type { AgentEdge } from "../../../types/work";
import { DagCanvas, type DagEdge, type DagNode } from "./DagCanvas";
import { taskTone } from "./statusTone";

interface Scope {
	username: string;
	graphSlug: string;
}

// ── plan ─────────────────────────────────────────────────────────────────────

export function PlanCanvas({
	username,
	graphSlug,
	projectKey,
	selectedTaskId,
	onSelectTask,
	onAddDependency,
	error,
}: Scope & {
	projectKey: string;
	selectedTaskId: string | null;
	onSelectTask: (id: string | null) => void;
	/** Drag card → card. The **only** canvas write on this kind. */
	onAddDependency: (taskId: string, dependsOnId: string) => void;
	error?: string | null;
}) {
	const plan = useProjectPlanQuery(username, graphSlug, projectKey);
	const critical = new Set(plan.data?.critical_path ?? []);

	const nodes: DagNode[] = (plan.data?.tasks ?? []).map((task) => ({
		id: task.id,
		label: task.title,
		sub: [
			task.assignee_name ?? "unassigned",
			task.due_at ? new Date(task.due_at).toLocaleDateString() : null,
		]
			.filter(Boolean)
			.join(" · "),
		column: task.wave,
		tone: taskTone(task.status),
	}));

	const edges: DagEdge[] = (plan.data?.edges ?? []).map((edge) => ({
		id: `${edge.source}->${edge.target}`,
		source: edge.source,
		target: edge.target,
		highlight: critical.has(edge.source) && critical.has(edge.target),
	}));

	return (
		<DagCanvas
			kind="plan"
			nodes={nodes}
			edges={edges}
			selectedNodeId={selectedTaskId}
			onSelectNode={(id) => onSelectTask(id === selectedTaskId ? null : id)}
			// `source` finishes first, so the *target* is the one that gains a
			// dependency — the direction the endpoint expects.
			onConnect={(source, target) => onAddDependency(target, source)}
			error={error}
			emptyHint="No tasks in this project yet. Add one, then drag between cards to say what waits on what."
		/>
	);
}

// ── workflow ─────────────────────────────────────────────────────────────────

export function WorkflowCanvas({
	username,
	graphSlug,
	workflowKey,
	selectedStepId,
	onSelectStep,
}: Scope & {
	workflowKey: string;
	selectedStepId: string | null;
	onSelectStep: (id: string | null) => void;
}) {
	const workflow = useWorkflowQuery(username, graphSlug, workflowKey);

	const order = useMemo(() => {
		const index = new Map<string, number>();
		(workflow.data?.nodes ?? []).forEach((n, i) => index.set(n.id, i));
		return index;
	}, [workflow.data]);

	const nodes: DagNode[] = (workflow.data?.nodes ?? []).map((step) => ({
		id: step.id,
		label: step.label,
		sub:
			step.pinned.length > 0
				? // A **count**, never a claim: the pin lives on an agent's envelope,
					// and a library entry is used by N of them (RFC-059 D2).
					`${step.task} · ${step.pinned_by_count > 1 ? `pinned by ${step.pinned_by_count}` : "pinned"}`
				: step.task,
		column: order.get(step.id) ?? 0,
	}));

	const edges: DagEdge[] = (workflow.data?.edges ?? []).map((edge) => ({
		id: `${edge.kind}:${edge.source}->${edge.target}`,
		source: edge.source,
		target: edge.target,
		label: edge.kind === "binding" ? edge.label : undefined,
		dashed: edge.kind === "binding",
	}));

	return (
		<DagCanvas
			kind="workflow"
			nodes={nodes}
			edges={edges}
			selectedNodeId={selectedStepId}
			onSelectNode={(id) => onSelectStep(id === selectedStepId ? null : id)}
			emptyHint="Pick a workflow from the panel to draw it."
		/>
	);
}

// ── envelope ─────────────────────────────────────────────────────────────────

export function EnvelopeCanvas({
	username,
	graphSlug,
	agentId,
	selectedStepId,
	onSelectStep,
}: Scope & {
	agentId: string;
	selectedStepId: string | null;
	onSelectStep: (id: string | null) => void;
}) {
	const agents = useAgentsQuery(username, graphSlug, {
		includeEphemeral: true,
		includeRetired: true,
	});
	const agent = agents.data?.items.find((a) => a.id === agentId);

	// Every task the interpreter knows, split by whether this envelope permits
	// it — "what this agent may not do" is as much of the answer as what it may.
	const ALL_TASKS = [
		"understand_intent",
		"plan_workflow",
		"translate_thought",
		"validate_query",
		"execute_graph_query",
		"shape_for_canvas",
		"verify_result",
		"spawn_agent",
		"delegate",
		"await_delegations",
		"create_task",
	];

	const spec = (agent?.workflow_spec ?? {}) as {
		allow?: string[];
		require?: { task: string; after: string }[];
		pins?: Record<string, Record<string, unknown>>;
	};
	const allow = new Set(spec.allow ?? []);

	const nodes: DagNode[] = ALL_TASKS.map((task) => ({
		id: task,
		label: task,
		sub: spec.pins?.[task]
			? `pinned: ${Object.keys(spec.pins[task]).join(", ")}`
			: undefined,
		column: allow.has(task) ? 0 : 1,
		tone: allow.has(task) ? "success" : "muted",
		disabled: !allow.has(task),
	}));

	const edges: DagEdge[] = (
		spec.require ?? [{ task: "execute_graph_query", after: "validate_query" }]
	)
		.filter((rule) => allow.has(rule.task) && allow.has(rule.after))
		.map((rule) => ({
			id: `require:${rule.after}->${rule.task}`,
			source: rule.after,
			target: rule.task,
			label: "requires",
		}));

	return (
		<DagCanvas
			kind="envelope"
			nodes={nodes}
			edges={edges}
			selectedNodeId={selectedStepId}
			onSelectNode={(id) => onSelectStep(id === selectedStepId ? null : id)}
			emptyHint="Pick an agent to draw what it is allowed to do."
		/>
	);
}

// ── lineage ──────────────────────────────────────────────────────────────────

export function LineageCanvas({
	username,
	graphSlug,
	agentId,
	selectedNodeId,
	selectedEdgeId,
	onSelectAgent,
	onSelectEdge,
	onOpenTask,
}: Scope & {
	agentId: string;
	selectedNodeId: string | null;
	selectedEdgeId: string | null;
	onSelectAgent: (id: string | null) => void;
	onSelectEdge: (edge: AgentEdge | null) => void;
	onOpenTask: (taskId: string) => void;
}) {
	const lineage = useAgentLineageQuery(username, graphSlug, agentId);

	const { nodes, edges } = useMemo(() => {
		const raw = lineage.data;
		if (!raw) return { nodes: [] as DagNode[], edges: [] as DagEdge[] };

		// Causal depth: people authored, agents were authored or spawned, tasks
		// were assigned. Three columns is the whole story.
		const column = (kind: string) =>
			kind === "user" ? 0 : kind === "agent" ? 1 : 2;

		return {
			nodes: raw.nodes.map((node) => ({
				id: node.id,
				label: node.label,
				sub:
					node.kind === "agent"
						? [
								node.agent_kind,
								node.lifetime === "ephemeral" ? "ephemeral" : null,
							]
								.filter(Boolean)
								.join(" · ")
						: node.kind === "task"
							? (node.status ?? "task")
							: "person",
				column: column(node.kind),
				tone:
					node.kind === "agent"
						? node.status === "retired"
							? "muted"
							: node.status === "paused"
								? "warning"
								: "success"
						: "muted",
				nodeKind: node.kind,
			})) as DagNode[],
			edges: raw.edges.map((edge) => ({
				id: edge.id,
				source: edge.source,
				target: edge.target,
				label: edge.label,
				dashed: edge.kind === "assigned",
			})) as DagEdge[],
		};
	}, [lineage.data]);

	return (
		<DagCanvas
			kind="lineage"
			nodes={nodes}
			edges={edges}
			selectedNodeId={selectedNodeId}
			selectedEdgeId={selectedEdgeId}
			onSelectNode={(id, node) => {
				// **The per-node-kind branch** (RFC-059 D6). An agent selects into
				// the roster; a task navigates, because the Agents panel has no row
				// for one; a person is inert — MVP has no person surface, so there
				// is nowhere to go and nothing to state.
				if (node.nodeKind === "agent") {
					onSelectAgent(id === selectedNodeId ? null : id);
					onSelectEdge(null);
				} else if (node.nodeKind === "task" && id) {
					onOpenTask(id);
				}
			}}
			onSelectEdge={(id) => {
				const edge = lineage.data?.edges.find((e) => e.id === id) ?? null;
				// Selecting an edge clears the roster's selected row: an edge is
				// selected, not an agent.
				onSelectEdge(id === selectedEdgeId ? null : edge);
				if (id !== selectedEdgeId) onSelectAgent(null);
			}}
			emptyHint="Pick an agent to draw who created it and what it has worked on."
		/>
	);
}
