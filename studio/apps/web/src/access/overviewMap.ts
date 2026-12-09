/**
 * The Access overview as a lane map: the engine's agents, policies and destinations laid into five lanes,
 * every link an edge of one type. Nothing is counted here; every figure stays the engine's.
 *
 * | Lane | Nodes | Edges out |
 * |---|---|---|
 * | `agents` | each agent | `job` to its job; `sends` (`sends_blocked` for a blocked agent) to each destination |
 * | `jobs` | each policy an agent holds as its job | `model` (`none` when hidden) · `read` · `read_write` · `none` · `tool` (`none` when off) |
 * | `reach` | each model, path and tool a shown job reaches | — |
 * | `caps` | each policy a shown destination is capped by | `cap` to the destination |
 * | `destinations` | each LLM provider and MCP server | — |
 *
 * A policy that is both a job and a cap is drawn once in each lane. A chip keeps the agents it names and
 * what they reach and send to; **Sees nothing** also keeps the destinations with no cap.
 */

import type { LaneMapEdge, LaneMapNode } from "@invana/canvas-ui";
import type { Overview } from "./queries";

export type Chip = "all" | "writes" | "cloud" | "sees_nothing" | "blocked";

export const CHIPS: { value: Chip; label: string }[] = [
	{ value: "all", label: "All" },
	{ value: "writes", label: "Writes" },
	{ value: "cloud", label: "Cloud" },
	{ value: "sees_nothing", label: "Sees nothing" },
	{ value: "blocked", label: "Blocked" },
];

export const LANES = [
	{ key: "agents", title: "AGENTS" },
	{ key: "jobs", title: "THEIR JOB POLICY" },
	{ key: "reach", title: "MODELS · FILES · TOOLS" },
	{ key: "caps", title: "CAPS" },
	{ key: "destinations", title: "LLM PROVIDERS · MCP SERVERS" },
];

/** A node's card hue: a categorical slot, or the theme accent. */
export const HUE = {
	agent: 1,
	job: "accent",
	model: 4,
	path: 3,
	tool: 7,
	cap: 6,
	destination: 2,
} as const;

export type NodeKind = keyof typeof HUE;

/** A map node's id, and back: `agent:<id>`, `job:<policy>`, `cap:<policy>`, `dest:<id>`, `model:…`. */
export const nodeId = (kind: NodeKind, id: string) =>
	`${kind === "destination" ? "dest" : kind}:${id}`;

export function parseNodeId(id: string): { kind: NodeKind; id: string } | null {
	const at = id.indexOf(":");
	if (at < 0) return null;
	const prefix = id.slice(0, at);
	const kind = (prefix === "dest" ? "destination" : prefix) as NodeKind;
	return kind in HUE ? { kind, id: id.slice(at + 1) } : null;
}

export interface LaneMap {
	nodes: LaneMapNode[];
	edges: LaneMapEdge[];
}

/** `o` as lanes, kept to what `chip` names; `storeName` names a file store or MCP server by its id. */
export function overviewMap(
	o: Overview,
	chip: Chip,
	storeName: (id: string) => string | undefined = () => undefined,
): LaneMap {
	const agents = o.agents.filter((a) =>
		chip === "all"
			? true
			: chip === "writes"
				? a.writes
				: chip === "cloud"
					? a.to_cloud
					: a.status === chip,
	);
	const sentTo = new Set(
		agents.flatMap((a) => a.sends_to.map((s) => s.destination_id)),
	);
	const destinations = o.destinations.filter(
		(d) =>
			chip === "all" ||
			sentTo.has(d.id) ||
			(chip === "sees_nothing" && d.cap_id === null),
	);
	const policy = new Map(o.policies.map((p) => [p.id, p]));
	const jobs = [
		...new Set(
			agents.flatMap((a) =>
				a.job_id && policy.has(a.job_id) ? [a.job_id] : [],
			),
		),
	];
	const caps = [
		...new Set(
			destinations.flatMap((d) =>
				d.cap_id && policy.has(d.cap_id) ? [d.cap_id] : [],
			),
		),
	];

	const nodes = new Map<string, LaneMapNode>();
	const edges = new Map<string, LaneMapEdge>();
	const node = (n: LaneMapNode) => {
		if (!nodes.has(n.id)) nodes.set(n.id, n);
	};
	const edge = (type: string, source: string, target: string) => {
		const id = `${type}:${source}>${target}`;
		edges.set(id, { id, source, target, type });
	};
	const shown = new Set(destinations.map((d) => d.id));

	for (const a of agents) {
		const id = nodeId("agent", a.id);
		node({
			id,
			lane: "agents",
			title: a.name,
			subtitle:
				a.status === "sees_nothing"
					? "sees nothing"
					: a.builtin_key
						? "the assistant"
						: "agent",
			hue: HUE.agent,
		});
		if (a.job_id && policy.has(a.job_id))
			edge("job", id, nodeId("job", a.job_id));
		for (const { destination_id: d } of a.sends_to)
			if (shown.has(d))
				edge(
					a.status === "blocked" ? "sends_blocked" : "sends",
					id,
					nodeId("destination", d),
				);
	}
	for (const pid of jobs) {
		const p = policy.get(pid);
		if (!p) continue;
		const id = nodeId("job", p.id);
		node({ id, lane: "jobs", title: p.name, subtitle: "job", hue: HUE.job });
		for (const m of p.models) {
			const to = nodeId("model", `${m.graph}/${m.model}`);
			node({
				id: to,
				lane: "reach",
				title: m.model,
				subtitle: `${m.graph} · model`,
				hue: HUE.model,
			});
			edge(
				m.level === "hidden" || m.level === "sealed" ? "none" : "model",
				id,
				to,
			);
		}
		for (const f of p.paths) {
			const to = nodeId("path", `${f.connection_id}/${f.path}`);
			node({
				id: to,
				lane: "reach",
				title: f.path,
				subtitle: storeName(f.connection_id) ?? "file store",
				hue: HUE.path,
			});
			edge(f.access, id, to);
		}
		for (const t of p.tools) {
			const to = nodeId("tool", `${t.connection_id}/${t.tool}`);
			node({
				id: to,
				lane: "reach",
				title: t.tool,
				subtitle: (t.connection_id && storeName(t.connection_id)) ?? "tool",
				hue: HUE.tool,
			});
			edge(t.mode === "allow" ? "tool" : "none", id, to);
		}
	}
	for (const pid of caps) {
		const p = policy.get(pid);
		if (p)
			node({
				id: nodeId("cap", p.id),
				lane: "caps",
				title: p.name,
				subtitle: "cap",
				hue: HUE.cap,
			});
	}
	for (const d of destinations) {
		const id = nodeId("destination", d.id);
		node({
			id,
			lane: "destinations",
			title: d.name,
			subtitle: `${d.private ? "Private" : "Cloud"}${d.cap_id ? "" : " · sees nothing"}`,
			hue: HUE.destination,
		});
		if (d.cap_id && policy.has(d.cap_id))
			edge("cap", nodeId("cap", d.cap_id), id);
	}
	return { nodes: [...nodes.values()], edges: [...edges.values()] };
}

/**
 * What lights when a node is selected. An agent: its job, what the job reaches, where it sends and the
 * cap there. A job: what it reaches and who holds it. A cap: the destinations it caps. A
 * destination: who sends to it and its cap. A model, path or tool: the jobs that reach it and their agents.
 */
export function pathOf(map: LaneMap, id: string): string[] {
	const out = new Map<string, LaneMapEdge[]>();
	const into = new Map<string, LaneMapEdge[]>();
	for (const e of map.edges) {
		(out.get(e.source) ?? out.set(e.source, []).get(e.source))?.push(e);
		(into.get(e.target) ?? into.set(e.target, []).get(e.target))?.push(e);
	}
	const lit = new Set([id]);
	const walk = (from: string, step: Map<string, LaneMapEdge[]>) => {
		const queue = [from];
		while (queue.length > 0) {
			const at = queue.pop() as string;
			for (const e of step.get(at) ?? []) {
				const next = step === out ? e.target : e.source;
				if (lit.has(next)) continue;
				lit.add(next);
				queue.push(next);
			}
		}
	};
	walk(id, out);
	walk(id, into);
	// An agent's or job's destinations carry their cap with them.
	for (const e of map.edges)
		if (
			e.type === "cap" &&
			lit.has(e.target) &&
			parseNodeId(id)?.kind !== "cap"
		)
			lit.add(e.source);
	return [...lit];
}
