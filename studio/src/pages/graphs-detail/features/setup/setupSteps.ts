import type { SettingsSection } from "@/pages/graphs-detail/shell/useSettingsPanel";
import type { SetupGate, SetupSection } from "@/types/graphs";

/**
 * What each setup step is called, why it is there, and where it is done
 * (docs/for-developers/modules/platform/features/setup.md §3).
 *
 * One list, two renderings: the board on the graph page and the timeline in the
 * Info panel read the same rows, so the sequence cannot say two different things
 * in two places. The engine owns every *fact* about a step — done, required,
 * blocked, broken — and this file owns only the words and the destination (SU2):
 * setup has no forms of its own, so a step opens the panel that already owns
 * that field, with its tab named.
 */
export interface SetupStepMeta {
	key: SetupSection;
	label: string;
	/** What the step asks for — one line, in the second person. */
	description: string;
	/** The docked panel it opens. Switched in place via
	 *  `useSettingsPanel().setSection` rather than navigated to: the step lives
	 *  inside the page, so this is not navigation. */
	settingsSection: SettingsSection;
	/** The tab inside that panel, where it has more than one (G24). */
	settingsTab?: string;
	/** The command that does the same thing at a terminal, where one exists
	 *  (SU6). `{graph}` is replaced with `owner/slug`. Importing has no Studio
	 *  write path at all, which is why the row carries it. */
	command?: string;
}

export interface SetupGateMeta {
	gate: SetupGate;
	title: string;
	/** What opens when the gate does. The whole reason the steps are grouped. */
	unlocks: string;
}

export const SETUP_GATE_META: readonly SetupGateMeta[] = [
	{
		gate: "connected",
		title: "Connected",
		unlocks: "Explorer, Query, introspection and model authoring",
	},
	{
		gate: "grounded",
		title: "Grounded",
		unlocks: "data on the canvas, and answers drawn from records",
	},
	{
		gate: "answering",
		title: "Answering",
		unlocks: "Ask, the Assistant, and every agent run",
	},
];

export const SETUP_STEPS: readonly SetupStepMeta[] = [
	{
		key: "graph_info",
		label: "Connect a database",
		description: "One Graph binds to one graph database.",
		settingsSection: "settings",
		settingsTab: "graph",
	},
	{
		key: "model",
		label: "Author a model",
		description:
			"Publish the node types and edge types this graph holds. Seed one from the database, or start from a starter.",
		settingsSection: "model",
	},
	{
		// The step keeps the `datasets` key — it is a persisted `setup_state`
		// field — but it opens the Imports journal, which is where a load shows up
		// (inspect-what-landed.md IW7).
		key: "datasets",
		label: "Bring data in",
		description: "Import records against a published model.",
		settingsSection: "imports",
		command: "invana datasets import --graph {graph} --model <Model> <path>",
	},
	{
		key: "providers",
		label: "Add an LLM provider",
		description:
			"Point the graph at the model you pay for, and ping it — saving stores it, the ping proves it.",
		settingsSection: "settings",
		settingsTab: "llms",
	},
	{
		key: "instructions",
		label: "Write the instructions",
		description: "What this graph is for, and how its agents behave.",
		settingsSection: "settings",
		settingsTab: "basic",
	},
	{
		key: "skills",
		label: "Define skills",
		description: "Playbooks the graph's agents may be offered.",
		settingsSection: "skills",
	},
];

export const SETUP_STEP_BY_KEY: Record<SetupSection, SetupStepMeta> =
	Object.fromEntries(SETUP_STEPS.map((s) => [s.key, s])) as Record<
		SetupSection,
		SetupStepMeta
	>;

/** The terminal line for a step, with the graph filled in. */
export function setupCommand(
	meta: SetupStepMeta,
	username: string,
	graphSlug: string,
): string | undefined {
	return meta.command?.replace("{graph}", `${username}/${graphSlug}`);
}

/**
 * What comes after ready — offers, not steps (SU4). None of these carries a
 * status: a product that opens with nine unfinished obligations reads as
 * homework.
 */
export const WHAT_NEXT: readonly {
	label: string;
	description: string;
	settingsSection: SettingsSection;
}[] = [
	{
		label: "Ask a question",
		description: "The first answer is what all of this was for.",
		settingsSection: "sessions",
	},
	{
		label: "Author an agent",
		description: "Bind a provider, skills and what it may run.",
		settingsSection: "agents",
	},
	{
		label: "Start a project",
		description: "Work, assigned to a person or an agent.",
		settingsSection: "projects",
	},
	{
		label: "Stitch a second model",
		description: "Two domains, answered as one.",
		settingsSection: "model",
	},
];
