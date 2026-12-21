/**
 * How a Graph's history reads. The engine answers the Graph's changes (an action
 * and the detail it was written with) and a type's or draft's edits; this
 * words them, picks a glyph and a link, and names who acted.
 *
 * | Export | Is |
 * |---|---|
 * | `CATEGORIES` | the Action filter's rows, each the engine actions it stands for |
 * | `describeEvent` | an event as its glyph, what it did, its detail line and a link |
 * | `describeChange` | one draft edit as words, with what it was and became |
 * | `Who` | the person, with a badge for an API key or the assistant |
 */
import { Badge } from "@invana/ui";
import {
	ArrowUp,
	Bot,
	CircleHelp,
	Compass,
	Layers,
	Link2,
	type LucideIcon,
	Palette,
	Pencil,
	Shapes,
	Trash2,
	Undo2,
	Upload,
	Wrench,
} from "lucide-react";
import { count } from "@/app/PageTitle";
import { modelPaths } from "./paths";
import type { DraftChange, HistoryAction, HistoryEvent } from "./queries";

/** The Action filter's rows: a name in the URL (`?action=`), its label and the engine actions it means. */
export const CATEGORIES: {
	id: string;
	label: string;
	actions: HistoryAction[];
}[] = [
	{ id: "publishes", label: "Publishes", actions: ["model_published"] },
	{
		id: "drafts",
		label: "Drafts",
		actions: ["draft_started", "draft_discarded"],
	},
	{
		id: "models",
		label: "Models",
		actions: [
			"model_created",
			"model_deleted",
			"model_repaired",
			"index_dropped",
			"model_hue_changed",
			"type_icon_changed",
		],
	},
	{
		id: "stitches",
		label: "Stitches",
		actions: ["stitch_declared", "stitch_changed", "stitch_removed"],
	},
	{
		id: "loads",
		label: "Loads",
		actions: ["load_settled", "load_undone"],
	},
	{ id: "worlds", label: "Worlds", actions: ["world_changed"] },
	{
		id: "assistant",
		label: "Assistant",
		actions: ["proposal_accepted", "proposal_rejected"],
	},
];

type Detail = Record<string, unknown>;

const text = (v: unknown): string => (typeof v === "string" ? v : "");
const num = (v: unknown): number => (typeof v === "number" ? v : 0);

/** One event, worded. `tone` colours its glyph; `link` is where the reader goes next. */
export interface EventView {
	icon: LucideIcon;
	tone?: "destructive";
	what: string;
	detail: string;
	link?: { label: string; to: string };
}

/** Which of a Graph's own things a World event names, as it was or became. */
function named(d: Detail): { name: string; made: boolean; gone: boolean } {
	return {
		name: text(d.name),
		made: d.before == null,
		gone: d.after == null,
	};
}

export function describeEvent(e: HistoryEvent, graph: string): EventView {
	const d = e.detail as Detail;
	const model = text(d.model);
	const modelLink = {
		label: "Open the model",
		to: modelPaths.model(graph, model),
	};
	switch (e.action) {
		case "model_published": {
			const note = text(d.note);
			return {
				icon: ArrowUp,
				what: `Published ${model} v${num(d.number)}`,
				detail: [note && `“${note}”`, count(num(d.changes), "change")]
					.filter(Boolean)
					.join(" · "),
				link: {
					label: "Open the versions",
					to: modelPaths.model(graph, model, "versions"),
				},
			};
		}
		case "draft_started":
			return {
				icon: Pencil,
				what: `Started the ${model} v${num(d.number)} draft`,
				detail: "",
				link: modelLink,
			};
		case "draft_discarded": {
			const changes = (d.changes as { op: string; target: string }[]) ?? [];
			return {
				icon: Trash2,
				what: `Discarded the ${model} v${num(d.number)} draft`,
				detail: changes.length
					? `${count(changes.length, "change")}: ${changes
							.slice(0, 2)
							.map((c) => `${c.op} ${c.target}`)
							.join(
								", ",
							)}${changes.length > 2 ? `, ${changes.length - 2} more` : ""}`
					: "no changes",
				link: modelLink,
			};
		}
		case "model_created":
			return {
				icon: Layers,
				what: `Created the model ${model}`,
				detail: text(d.how),
				link: modelLink,
			};
		case "model_deleted":
			return {
				icon: Trash2,
				tone: "destructive",
				what: `Deleted the model ${model}`,
				detail: d.linkml
					? `kept as LinkML (its v${num(d.version)}) · ${count(num(d.versions), "version")}`
					: count(num(d.versions), "version"),
			};
		case "model_repaired": {
			const created = (d.created as string[]) ?? [];
			return {
				icon: Wrench,
				what: `Repaired ${model}`,
				detail: created.length
					? `created ${created.join(", ")}`
					: "nothing was missing",
				link: modelLink,
			};
		}
		case "model_hue_changed":
			return {
				icon: Palette,
				what: `Changed the colour of ${model}`,
				detail: `colour ${num(d.before)} → colour ${num(d.after)}`,
				link: modelLink,
			};
		case "type_icon_changed":
			return {
				icon: Shapes,
				what:
					d.after === null || d.after === undefined
						? `Set the icon of ${text(d.type)} back to the hexagon`
						: `Set the icon of ${text(d.type)} to ${text(d.after)}`,
				detail: `${model} · was ${text(d.before) || "the hexagon"}`,
				link: modelLink,
			};
		case "index_dropped":
			return {
				icon: Trash2,
				tone: "destructive",
				what: `Dropped an index of ${model}`,
				detail: String(d.dropped),
				link: modelLink,
			};
		case "stitch_declared":
		case "stitch_changed":
		case "stitch_removed": {
			const after = (d.after ?? d.before) as Detail | null;
			const verb = {
				stitch_declared: "Declared",
				stitch_changed: "Changed",
				stitch_removed: "Removed",
			}[e.action];
			return {
				icon: Link2,
				what: `${verb} a stitch`,
				detail: after
					? [text(after.from_model), text(after.to_model)]
							.filter(Boolean)
							.join(" → ")
					: "",
				link:
					e.action === "stitch_removed"
						? undefined
						: {
								label: "Open the stitch",
								to: modelPaths.stitch(graph, text(d.stitch)),
							},
			};
		}
		case "load_settled": {
			const parts = [
				d.created != null && `${num(d.created).toLocaleString()} created`,
				d.merged != null && `${num(d.merged).toLocaleString()} merged`,
				d.updated != null && `${num(d.updated).toLocaleString()} updated`,
				num(d.refused) > 0 && `${num(d.refused).toLocaleString()} refused`,
			].filter(Boolean);
			return {
				icon: Upload,
				what: `Load ${text(d.state) === "failed" ? "failed" : "settled"}: ${text(d.source)}`,
				detail: parts.join(" · "),
				link: {
					label: "Open the load",
					to: modelPaths.load(graph, text(d.load)),
				},
			};
		}
		case "load_undone":
			return {
				icon: Undo2,
				what: "Undid a load",
				detail: `${num(d.removed).toLocaleString()} removed · ${num(d.restored).toLocaleString()} restored`,
				link: {
					label: "Open the load",
					to: modelPaths.load(graph, text(d.load)),
				},
			};
		case "world_changed": {
			const w = named(d);
			return {
				icon: Compass,
				what: `${w.made ? "Created" : w.gone ? "Deleted" : "Changed"} the World ${w.name}`,
				detail: "",
				link: w.gone
					? undefined
					: {
							label: "Open the World",
							to: modelPaths.world(graph, w.name),
						},
			};
		}
		case "proposal_accepted":
			return {
				icon: Bot,
				what:
					e.status === 409
						? "A step of the assistant’s proposal no longer fit"
						: "Accepted a step of the assistant’s proposal",
				detail: [text(d.kind), text(d.target)].filter(Boolean).join(" · "),
			};
		case "proposal_rejected":
			return {
				icon: Bot,
				what: "Rejected a step of the assistant’s proposal",
				detail: [text(d.kind), text(d.target)].filter(Boolean).join(" · "),
			};
		default:
			return {
				icon: CircleHelp,
				what: e.action.replaceAll("_", " "),
				detail: "",
			};
	}
}

/** The fields an edit changed, as `was` and `became`, leaving out a type's property list (each property is its own edit). */
function delta(c: DraftChange): { was: string; became: string } {
	const before = (c.before ?? {}) as Detail;
	const after = (c.after ?? {}) as Detail;
	const show = (v: unknown) =>
		v == null || v === ""
			? "—"
			: typeof v === "object"
				? JSON.stringify(v)
				: String(v);
	if (c.kind === "property" && c.op !== "change")
		return {
			was: c.before ? show(before.range ?? "string") : "—",
			became: c.after ? show(after.range ?? "string") : "—",
		};
	const keys = [...new Set([...Object.keys(before), ...Object.keys(after)])]
		.filter((k) => k !== "properties" && k !== "key")
		.filter((k) => JSON.stringify(before[k]) !== JSON.stringify(after[k]));
	if (c.op === "add" || c.op === "remove") return { was: "—", became: "—" };
	return {
		was: keys.map((k) => `${k} ${show(before[k])}`).join(" · ") || "—",
		became: keys.map((k) => `${k} ${show(after[k])}`).join(" · ") || "—",
	};
}

/** One draft edit as `added airport.opened`, with what it was and became. */
export function describeChange(c: DraftChange): {
	what: string;
	was: string;
	became: string;
} {
	const verb = {
		add: "added",
		change: "changed",
		remove: "removed",
		adopt: "adopted an index on",
		import: "drafted",
	}[c.op];
	const noun =
		c.kind === "model"
			? ""
			: c.kind === "property"
				? ""
				: `${c.kind.replace("_", " ")} `;
	return { what: `${verb} ${noun}${c.target}`, ...delta(c) };
}

/** Who acted: the person, then a badge saying how — `API key` when a key did it, `Assistant` when it went through the assistant. */
export function Who({
	name,
	apiKey,
	assistant,
}: {
	name: string | null | undefined;
	apiKey?: boolean;
	assistant?: boolean;
}) {
	return (
		<span className="inline-flex items-center gap-1.5 whitespace-nowrap">
			{name ?? "a deleted user"}
			{apiKey && <Badge variant="outline">API key</Badge>}
			{assistant && <Badge variant="outline">Assistant</Badge>}
		</span>
	);
}
