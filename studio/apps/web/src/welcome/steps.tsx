/**
 * The Welcome wizard's five feature steps: what each is, three pointers, where it lives, and its example.
 *
 * The headlines name the five Core features of the repository README; nothing else of it is restated here.
 * Pointers are text: nothing runs before the password is changed.
 */
import type { ComponentType } from "react";
import {
	AskExample,
	ConnectExample,
	GovernExample,
	ModelExample,
	TraceExample,
} from "./examples";

export interface Pointer {
	/** The bold name: the thing to do or find. */
	name: string;
	/** What it does. */
	text: string;
}

export interface Feature {
	/** The stepper's label. */
	short: string;
	/** The README's feature name. */
	title: string;
	/** Where it lives in Invana, shown over the title and on the example. */
	where: string;
	/** One sentence on what it is. */
	what: string;
	pointers: [Pointer, Pointer, Pointer];
	Example: ComponentType;
}

export const FEATURES: Feature[] = [
	{
		short: "Govern",
		title: "Governed access",
		where: "Model › Data › Worlds, and Access › Policies",
		what: "Decide what a read sees, and what each agent and LLM gets of a field.",
		pointers: [
			{
				name: "Create a World",
				text: "the models, types, time window and map area a person sees.",
			},
			{
				name: "Set a policy",
				text: "what each agent and LLM gets of a field, from Readable down to Sealed.",
			},
			{
				name: "One set of rules",
				text: "applies to queries, records, loads and boards.",
			},
		],
		Example: GovernExample,
	},
	{
		short: "Connect",
		title: "Your graph database, no copy",
		where: "Settings › Connections",
		what: "Invana reads your graph where it lives, in Cypher or Gremlin, with one query plan.",
		pointers: [
			{
				name: "Pick your database",
				text: "Neo4j, Memgraph, ArcadeDB, JanusGraph or TinkerGraph.",
			},
			{
				name: "Enter its address",
				text: "Invana reads the graph in place. Nothing is copied.",
			},
			{
				name: "Test the connection",
				text: "before you add it, so a wrong address shows now.",
			},
		],
		Example: ConnectExample,
	},
	{
		short: "Model",
		title: "Ontology editor",
		where: "Model › New model",
		what: "Name the node and edge types in your data, then publish the model.",
		pointers: [
			{
				name: "Start from the data",
				text: "or from a file, a starter, or blank.",
			},
			{
				name: "Pick the labels",
				text: "to read. Invana drafts the node and edge types.",
			},
			{
				name: "Review the draft, then publish",
				text: "Explore and the assistant read only published models.",
			},
		],
		Example: ModelExample,
	},
	{
		short: "Ask",
		title: "Assistant and live boards",
		where: "Explore",
		what: "Ask in plain words. The assistant builds a board of up to 12 live panels.",
		pointers: [
			{ name: "Ask", text: "a question in plain words." },
			{
				name: "Read the board",
				text: "a graph, table, map, chart or narrative, each panel a live query.",
			},
			{
				name: "Trace a number",
				text: "every number in the narrative points at a panel's value.",
			},
		],
		Example: AskExample,
	},
	{
		short: "Trace",
		title: "LLM observability",
		where: "Conversations and usage",
		what: "See exactly what every LLM and every tool was sent, and what came back. Tokens and usage come with it.",
		pointers: [
			{
				name: "Open a conversation",
				text: "as a trace of its steps: each LLM call, tool call and query.",
			},
			{
				name: "Click a step",
				text: "to see what it was sent: the prompt to the LLM, the arguments to a tool.",
			},
			{
				name: "Check what came back",
				text: "and what came back: a Masked field goes as a stand-in, so you can prove what never left.",
			},
		],
		Example: TraceExample,
	},
];

/** The stepper's six labels: the five features, then the password. */
export const STEP_LABELS = [...FEATURES.map((f) => f.short), "Password"];
