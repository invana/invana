/**
 * The canvas `kind` taxonomy, and the law that governs a click on each.
 *
 * ## The canvas law (docs/for-developers/modules/explore/features/selection-and-the-panel.md, `studio.md` § 6)
 *
 * > The canvas **selects and draws**. The panel **edits**. A gesture on the
 * > canvas writes only where the **geometry is the datum** — drawing an edge
 * > *is* creating the relationship — and even then it hands off to the same
 * > form the panel uses.
 *
 * Exactly **two** of the six kinds write from a gesture, and both write the
 * same thing: an edge, because drawing it is the only natural way to say it.
 * Everything a user would call a "setting" — a name, an arg, a budget, an
 * assignee, a colour — is edited in the panel, on every kind, with no
 * exception. A new exception is argued in an RFC, never added in code.
 *
 * ## Why this file exists
 *
 * `CanvasTabsBar` switches tools, inspector, legend and footer by kind
 * (docs/for-developers/modules/explore/spec.md / docs/for-developers/modules/explore/features/selection-and-the-panel.md F4), and the selection handler branches by kind too.
 * Keeping the table here means those two never drift, and adding a seventh
 * kind is one entry rather than a hunt.
 */

import {
	Bot,
	Boxes,
	Database,
	GitBranch,
	ListTree,
	Workflow,
} from "lucide-react";
import type { ElementType } from "react";

export type CanvasKind =
	| "data"
	| "model"
	| "plan"
	| "workflow"
	| "envelope"
	| "lineage";

/** What a click on a node does. */
export type ClickBehaviour =
	| "select" // highlights, and the panel's detail block states the fact
	| "navigate" // opens a different panel — the node is not of this panel's kind
	| "inert"; // nothing to show, and nowhere to go

export interface CanvasKindSpec {
	kind: CanvasKind;
	label: string;
	icon: ElementType;
	/** What the nodes stand for — the legend's first line. */
	nodes: string;
	/** What the edges stand for. */
	edges: string;
	/**
	 * Whether a canvas **gesture** writes. True for exactly `model` and `plan`;
	 * see the law above before adding a third.
	 */
	writesFromGesture: boolean;
	/** Which panel holds this kind's detail block. */
	panel: string;
	/** The Layers panel is a `data`-only affordance (docs/for-developers/modules/explore/features/selection-and-the-panel.md). */
	hasLayers: boolean;
	/** Per-kind footer copy, before any live counts are appended. */
	footer: string;
}

export const CANVAS_KINDS: Record<CanvasKind, CanvasKindSpec> = {
	data: {
		kind: "data",
		label: "Canvas",
		icon: Database,
		nodes: "records in the bound graph",
		edges: "relationships",
		// The bound graph DB is read-only from Studio: `execute.read_only` is
		// pinned on every agent's envelope, and the validator rejects a plan
		// that tries to unset it.
		writesFromGesture: false,
		panel: "sessions",
		hasLayers: true,
		footer: "ACTIVE",
	},
	model: {
		kind: "model",
		label: "Model",
		icon: Boxes,
		nodes: "node types",
		edges: "edge types",
		// Add · Connect · Delete, on an editable draft only (docs/for-developers/modules/connect-and-model/features/model-editor.md).
		writesFromGesture: true,
		panel: "model",
		hasLayers: false,
		footer: "DRAFT",
	},
	plan: {
		kind: "plan",
		label: "Plan",
		icon: ListTree,
		nodes: "tasks",
		edges: "dependencies (finish → start)",
		// Drag card → card adds a dependency (docs/for-developers/modules/work/spec.mda).
		writesFromGesture: true,
		panel: "projects",
		hasLayers: false,
		footer: "PLAN",
	},
	workflow: {
		kind: "workflow",
		label: "Workflow",
		icon: Workflow,
		nodes: "steps",
		edges: "required order + ${steps.X.y} bindings",
		// Authoring a workflow is out of MVP; a canvas is not a loophole in a
		// threat model (docs/for-developers/modules/explore/features/selection-and-the-panel.md).
		writesFromGesture: false,
		// The library is the **Plans** drawer of the Tasks stack; a workflow is a
		// reusable TaskPlan, not a panel of its own (G30 · G33).
		panel: "tasks",
		hasLayers: false,
		footer: "LIBRARY",
	},
	envelope: {
		kind: "envelope",
		label: "Envelope",
		icon: Bot,
		nodes: "allowed / disallowed steps",
		edges: "require preconditions",
		// The envelope *is* editable — but in the panel, with Save.
		writesFromGesture: false,
		panel: "agents",
		hasLayers: false,
		footer: "ENVELOPE",
	},
	lineage: {
		kind: "lineage",
		label: "Lineage",
		icon: GitBranch,
		nodes: "agents · people · tasks",
		edges: "authored · spawned · delegated-for",
		// A trace is a record of what happened.
		writesFromGesture: false,
		panel: "agents",
		hasLayers: false,
		footer: "TRACE",
	},
};

/** A kind the tabs bar does not know falls back to pan/zoom/select. */
export function specFor(kind: string | undefined): CanvasKindSpec {
	return CANVAS_KINDS[(kind ?? "data") as CanvasKind] ?? CANVAS_KINDS.data;
}

/**
 * What a click on one node should do.
 *
 * Five kinds are unambiguous, because every node is the same kind of thing as
 * the rows in the open panel. `lineage` breaks that — its nodes are agents,
 * people and tasks — so it is the one kind with a per-node branch (docs/for-developers/modules/agents/features/lineage.md):
 * an *agent* selects into the roster, a *task* navigates to Tasks, a *person*
 * is inert because MVP has no person surface.
 */
export function clickBehaviour(
	kind: CanvasKind,
	nodeKind?: string,
): ClickBehaviour {
	if (kind !== "lineage") return "select";
	if (nodeKind === "agent") return "select";
	if (nodeKind === "task") return "navigate";
	return "inert";
}
