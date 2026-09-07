/**
 * The four small-DAG canvas kinds — `plan` · `workflow` · `envelope` ·
 * `lineage` — drawn as one component.
 *
 * ## Why SVG rather than `@invana/canvas`
 *
 * `@invana/canvas` exists for the **data** graph: 100K+ records at 60fps on
 * WebGPU, with layers, styling and incremental append. These four draw at most
 * a few dozen boxes with text on the edges, are laid out deterministically in
 * columns, and need selectable *edges* with labels — which is a different job,
 * not a smaller one. Rendering them through the Pixi pipeline would mean
 * reimplementing text-heavy edge labels and column layout inside a renderer
 * tuned for the opposite trade-off.
 *
 * `CLAUDE.md` #10 says no PixiJS code in Studio, and there is none here: this
 * is plain SVG, and the data canvas still goes through `@invana/canvas-react`.
 * Recorded in `studio.md` § 6 so the exception is on the record rather than
 * discovered later.
 *
 * ## What a click does
 *
 * The canvas **selects and draws** (RFC-059 § 2). This component never writes
 * — it reports selection upward and lets the panel state the fact. The one
 * gesture that writes anywhere near it is the Plan tab's drag card → card,
 * which is handled by the caller through `onConnect` and goes to the same
 * endpoint the panel uses.
 */

import { cn } from "@invana/ui";
import { useMemo, useState } from "react";
import type { CanvasKind } from "../canvasKinds";

export interface DagNode {
	id: string;
	label: string;
	/** Second line — an assignee, a task key, a status. */
	sub?: string;
	/** Left-to-right column. Waves on a plan; step order elsewhere. */
	column: number;
	tone?: "muted" | "primary" | "warning" | "danger" | "success";
	/** Drawn dashed — a disallowed step on an envelope. */
	disabled?: boolean;
	/** `lineage` only: which of agent / user / task this node is. */
	nodeKind?: string;
}

export interface DagEdge {
	id: string;
	source: string;
	target: string;
	label?: string;
	/** `binding` edges are dashed; `order` edges are solid. */
	dashed?: boolean;
	/** On the critical path — the one thing drawn in the accent colour. */
	highlight?: boolean;
}

interface Props {
	kind: CanvasKind;
	nodes: DagNode[];
	edges: DagEdge[];
	selectedNodeId?: string | null;
	selectedEdgeId?: string | null;
	onSelectNode?: (id: string | null, node: DagNode) => void;
	onSelectEdge?: (id: string | null, edge: DagEdge) => void;
	/** Drag node → node. Only the `plan` kind passes this (RFC-057 § 6.2a). */
	onConnect?: (sourceId: string, targetId: string) => void;
	/** Shown under the legend — e.g. a 422 that named the loop. */
	error?: string | null;
	emptyHint?: string;
}

const NODE_W = 176;
const NODE_H = 52;
const COL_GAP = 92;
const ROW_GAP = 22;
const PAD = 28;

const TONE_STROKE: Record<string, string> = {
	muted: "var(--border)",
	primary: "var(--primary)",
	warning: "rgb(245 158 11 / 0.7)",
	danger: "var(--destructive)",
	success: "rgb(16 185 129 / 0.7)",
};

export function DagCanvas({
	kind,
	nodes,
	edges,
	selectedNodeId,
	selectedEdgeId,
	onSelectNode,
	onSelectEdge,
	onConnect,
	error,
	emptyHint,
}: Props) {
	const [dragFrom, setDragFrom] = useState<string | null>(null);

	const layout = useMemo(() => {
		// Columns are the semantic axis on every kind: waves on a plan, order on
		// a workflow, depth on a lineage. Rows inside a column are just packing.
		const byColumn = new Map<number, DagNode[]>();
		for (const node of nodes) {
			const list = byColumn.get(node.column) ?? [];
			list.push(node);
			byColumn.set(node.column, list);
		}
		const positions = new Map<string, { x: number; y: number }>();
		const columns = [...byColumn.keys()].sort((a, b) => a - b);
		let width = PAD * 2;
		let height = PAD * 2;
		columns.forEach((column, index) => {
			const list = byColumn.get(column) ?? [];
			const x = PAD + index * (NODE_W + COL_GAP);
			list.forEach((node, row) => {
				const y = PAD + row * (NODE_H + ROW_GAP);
				positions.set(node.id, { x, y });
				height = Math.max(height, y + NODE_H + PAD);
			});
			width = Math.max(width, x + NODE_W + PAD);
		});
		return { positions, columns, width, height };
	}, [nodes]);

	if (!nodes.length) {
		return (
			<div className="flex h-full w-full items-center justify-center p-6 text-center text-sm text-muted-foreground">
				{emptyHint ?? "Nothing to draw yet."}
			</div>
		);
	}

	return (
		<div className="relative h-full w-full overflow-auto bg-background">
			<svg
				width={layout.width}
				height={layout.height}
				role="img"
				aria-label={`${kind} canvas`}
				className="block"
			>
				<title>{kind} canvas</title>
				<defs>
					<marker
						id="dag-arrow"
						viewBox="0 0 8 8"
						refX="7"
						refY="4"
						markerWidth="6"
						markerHeight="6"
						orient="auto-start-reverse"
					>
						<path d="M0,0 L8,4 L0,8 z" fill="var(--muted-foreground)" />
					</marker>
					<marker
						id="dag-arrow-on"
						viewBox="0 0 8 8"
						refX="7"
						refY="4"
						markerWidth="6"
						markerHeight="6"
						orient="auto-start-reverse"
					>
						<path d="M0,0 L8,4 L0,8 z" fill="var(--primary)" />
					</marker>
				</defs>

				{edges.map((edge) => {
					const from = layout.positions.get(edge.source);
					const to = layout.positions.get(edge.target);
					if (!from || !to) return null;
					const x1 = from.x + NODE_W;
					const y1 = from.y + NODE_H / 2;
					const x2 = to.x;
					const y2 = to.y + NODE_H / 2;
					const mid = (x1 + x2) / 2;
					const path = `M ${x1} ${y1} C ${mid} ${y1}, ${mid} ${y2}, ${x2} ${y2}`;
					const on = edge.id === selectedEdgeId;
					return (
						<g key={edge.id}>
							{/* A wide transparent path is the click target — a 1px stroke
							    is not something a person can reliably hit, and selecting an
							    edge is the whole point of the lineage kind (D7). */}
							<path
								d={path}
								fill="none"
								stroke="transparent"
								strokeWidth={12}
								className={onSelectEdge ? "cursor-pointer" : undefined}
								role={onSelectEdge ? "button" : undefined}
								tabIndex={onSelectEdge ? 0 : undefined}
								aria-label={edge.label ?? `${edge.source} → ${edge.target}`}
								onClick={() => onSelectEdge?.(edge.id, edge)}
								onKeyDown={(e) => {
									if (e.key === "Enter" || e.key === " ") {
										e.preventDefault();
										onSelectEdge?.(edge.id, edge);
									}
								}}
							/>
							<path
								d={path}
								fill="none"
								stroke={
									on || edge.highlight
										? "var(--primary)"
										: "var(--muted-foreground)"
								}
								strokeOpacity={on || edge.highlight ? 1 : 0.45}
								strokeWidth={on ? 2.5 : edge.highlight ? 2 : 1.25}
								strokeDasharray={edge.dashed ? "4 3" : undefined}
								markerEnd={`url(#${on || edge.highlight ? "dag-arrow-on" : "dag-arrow"})`}
							/>
							{edge.label ? (
								<text
									x={mid}
									y={(y1 + y2) / 2 - 5}
									textAnchor="middle"
									className="fill-muted-foreground font-mono"
									style={{ fontSize: 9.5 }}
								>
									{edge.label}
								</text>
							) : null}
						</g>
					);
				})}

				{nodes.map((node) => {
					const at = layout.positions.get(node.id);
					if (!at) return null;
					const on = node.id === selectedNodeId;
					return (
						<g
							key={node.id}
							transform={`translate(${at.x},${at.y})`}
							className={onSelectNode ? "cursor-pointer" : undefined}
							role={onSelectNode ? "button" : undefined}
							tabIndex={onSelectNode ? 0 : undefined}
							aria-label={node.label}
							onClick={() => onSelectNode?.(node.id, node)}
							onKeyDown={(e) => {
								if (e.key === "Enter" || e.key === " ") {
									e.preventDefault();
									onSelectNode?.(node.id, node);
								}
							}}
							onPointerDown={() => onConnect && setDragFrom(node.id)}
							onPointerUp={() => {
								if (onConnect && dragFrom && dragFrom !== node.id) {
									onConnect(dragFrom, node.id);
								}
								setDragFrom(null);
							}}
						>
							{/* The selection ring: the same treatment the model canvas
							    already uses for a selected node type. */}
							{on ? (
								<rect
									x={-3}
									y={-3}
									width={NODE_W + 6}
									height={NODE_H + 6}
									rx={7}
									fill="var(--primary)"
									fillOpacity={0.12}
									stroke="var(--primary)"
									strokeOpacity={0.35}
								/>
							) : null}
							<rect
								width={NODE_W}
								height={NODE_H}
								rx={5}
								fill="var(--card)"
								stroke={
									on ? "var(--primary)" : TONE_STROKE[node.tone ?? "muted"]
								}
								strokeWidth={on ? 1.75 : 1}
								strokeDasharray={node.disabled ? "4 3" : undefined}
								opacity={node.disabled ? 0.55 : 1}
							/>
							{/* A status stripe rather than a filled card: the card stays
							    legible in both themes, and the stripe reads at a glance. */}
							<rect
								width={3}
								height={NODE_H}
								rx={1.5}
								fill={TONE_STROKE[node.tone ?? "muted"]}
							/>
							<text
								x={12}
								y={21}
								className="fill-foreground"
								style={{ fontSize: 12 }}
							>
								{truncate(node.label, 24)}
							</text>
							{node.sub ? (
								<text
									x={12}
									y={37}
									className="fill-muted-foreground"
									style={{ fontSize: 10.5 }}
								>
									{truncate(node.sub, 28)}
								</text>
							) : null}
						</g>
					);
				})}
			</svg>

			<Legend kind={kind} error={error} />
		</div>
	);
}

function Legend({ kind, error }: { kind: CanvasKind; error?: string | null }) {
	const notes: Record<CanvasKind, string> = {
		plan: "Columns are waves — tasks in one can run in parallel. Green is the critical path. Drag a card onto another to add a dependency.",
		workflow:
			"Solid edges are required order; dashed edges are ${steps.X.y} bindings. Clicking a step selects it — nothing here is editable.",
		envelope:
			"Solid boxes are steps this agent may run; dashed ones it may not. Edges are `require` preconditions.",
		lineage:
			"Agents, people and tasks. Click an edge to see the event it stands for: actor, on behalf of whom, caused by what.",
		data: "",
		model: "",
	};
	return (
		<div
			className={cn(
				"pointer-events-none absolute bottom-2 left-2 right-2 max-w-2xl rounded-sm border bg-card/90 px-2 py-1 text-[10.5px] backdrop-blur",
				error ? "border-destructive/50" : "border-border",
			)}
		>
			{error ? (
				<span className="text-destructive">{error}</span>
			) : (
				<span className="text-muted-foreground">{notes[kind]}</span>
			)}
		</div>
	);
}

function truncate(text: string, max: number): string {
	return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}
