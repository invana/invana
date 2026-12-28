/**
 * Raising a cap, in data and words: the cap's tabs with a change in place, and the engine's list of who gains
 * what as the dialog says it. Every figure and reason is the engine's; this only words them.
 *
 *     const body = raisedCap(cap, check.raise);        // what is saved
 *     gainWords(gain, { checked: true });              // "318 files: what it needs"
 *     heldWords(gain);                                 // "its job reads no files"
 *     changesSince(before, after);                     // the rows that are new since the list was shown
 */

import { accessRung } from "@invana/ui";
import type { Check, Policy } from "@/agents/queries";
import type { Gain, PolicyIn } from "./queries";

/** What a raise opens: fields and paths; and what stays as it is, the cap's None paths and the fields pinned. */
export type Change = Check["raise"];
type Held = Gain["held"][number];
type PathGain = Gain["paths"][number];

/**
 * `cap` with `change` in place. A field of a model it does not cover adds that model at Hidden; the fields the change
 * would move without naming are pinned where they are by rows of their own.
 */
export function raisedCap(cap: Policy, change: Change): PolicyIn {
	const { fields = [], paths = [], kept: shut = [] } = change;
	const rows = [
		...fields.map(({ graph, target, level }) => ({ graph, target, level })),
		...shut.map(({ graph, target, level }) => ({ graph, target, level })),
	];
	const models = [...cap.models];
	for (const { graph, target } of fields) {
		const model = target.split(".")[0] ?? "";
		if (!models.some((m) => m.graph === graph && m.model === model))
			models.push({ graph, model, default_level: "hidden" });
	}
	const kept = cap.fields.filter(
		(x) => !rows.some((f) => f.graph === x.graph && f.target === x.target),
	);
	const others = cap.paths.filter(
		(x) =>
			!paths.some(
				(p) => p.connection_id === x.connection_id && p.path === x.path,
			),
	);
	return {
		name: cap.name,
		note: cap.note,
		records: cap.records,
		tools: cap.tools,
		models,
		fields: [...kept, ...rows],
		paths: [
			...others,
			...paths.map((p) => ({ ...p, access: "read" as const })),
		],
	};
}

/** A field refused that stays closed, and the field that would have to move with it. */
export const blockedWords = (b: { target: string; needs: string }) =>
	b.needs === b.target
		? `${shortField(b.target)} stays closed: it can't be raised without changing more than was refused.`
		: `${shortField(b.target)} stays closed: it can't be raised without changing ${shortField(b.needs)} too.`;

/** `a`, `a and b`, `a, b and c`; with `last`, `a, b or c`. */
export function list(words: string[], last: "and" | "or" = "and"): string {
	return words.length < 2
		? (words[0] ?? "")
		: `${words.slice(0, -1).join(", ")} ${last} ${words[words.length - 1]}`;
}

/** A field without its model, as the board names it: `airport.city`. */
export const shortField = (target: string) =>
	target.split(".").slice(1).join(".") || target;

const levelName = (level: string | null) =>
	(level && accessRung(level as Parameters<typeof accessRung>[0])?.label) ||
	(level ?? "");

export const gainsNothing = (g: Gain) =>
	!g.fields.length && !g.paths.length && !g.tools.length;

/** `Document.content Readable`; three or more of one model: `3 fields of Billing, Invoice.payer Masked`. */
function fieldWords(g: Gain): string {
	const all = g.fields.map(
		(f) => `${shortField(f.target)} ${levelName(f.level)}`,
	);
	if (g.more_fields) return `${all.length + g.more_fields} fields`;
	if (all.length < 3) return list(all);
	const models = new Set(g.fields.map((f) => f.target.split(".")[0]));
	const lower = g.fields.filter((f) => f.level !== "readable");
	const of = models.size === 1 ? ` of ${[...models][0]}` : "";
	return [
		`${all.length} fields${of}`,
		...(lower.length > 3 ? [`${lower.length} of them below Readable`] : []),
		...(lower.length > 3 ? [] : lower).map(
			(f) => `${shortField(f.target)} ${levelName(f.level)}`,
		),
	].join(", ");
}

/** How many files a path opens: a failed count and a partial one say so, and neither reads as none. */
function fileWords(p: PathGain, named: boolean): string {
	const where = named ? ` in ${p.path}` : "";
	if (p.files == null) return `files${where}, not counted`;
	const n = `${p.files.toLocaleString()} ${p.files === 1 ? "file" : "files"}${where}`;
	if (!p.more_files) return n;
	return p.files === 0
		? `none among the files listed${where}, but there may be more`
		: `at least ${n}`;
}

/** At an MCP server a path opens the agent's calls there after it has read one of its files, not the files. */
function callWords(p: PathGain, named: boolean): string {
	const where = named ? ` in ${p.path}` : "";
	if (p.files == null)
		return `tool calls after reading a file${where}, not counted`;
	return p.files === 0
		? `tool calls after reading such a file: ${fileWords(p, named)}`
		: `tool calls after reading one of ${fileWords(p, named)}`;
}

/** Why the agent gains a path: it is what the agent checked needs, or its own job reads it too. */
function pathReason(p: PathGain): string {
	if (p.part) return `its job reads only ${p.job_path}`;
	return p.job_path === p.path
		? "its job reads the same path"
		: `its job reads ${p.job_path}, so it gains them too`;
}

/** What one agent would gain at one destination, in words. */
export function gainWords(g: Gain, { checked }: { checked: boolean }): string {
	const named = g.paths.length > 1;
	const reason = (p: PathGain) => (checked || g.by_job ? "" : pathReason(p));
	const paths = g.paths.map((p) => {
		if (g.kind === "mcp") return callWords(p, named);
		const why = g.paths.length > 1 || g.fields.length ? reason(p) : "";
		return `${fileWords(p, named)}${why && ` (${why})`}`;
	});
	const what = list([
		...(g.fields.length ? [fieldWords(g)] : []),
		...paths,
		...(g.tools.length ? [`the tools ${g.tools.join(", ")}`] : []),
	]);
	if (g.by_job) return `${what}, through its job`;
	if (g.kind === "mcp") return what;
	if (checked) return `${what}: what it needs`;
	const [only] = g.paths;
	return only && g.paths.length === 1 && !g.fields.length
		? `${what}: ${pathReason(only)}`
		: what;
}

/** Each reason once: `reads no files`, `keeps Document.content Hidden`, `gives no field of Billing`. */
function heldPhrases(held: Held[], more: number, sends: boolean): string[] {
	const phrases: string[] = [];
	const kept = new Map<string, string[]>();
	for (const h of held) {
		if (h.level === "none")
			phrases.push(
				h.target
					? `doesn't read ${h.target}`
					: sends
						? "sends no files"
						: "reads no files",
			);
		else if (h.target && !h.target.includes("."))
			phrases.push(`gives no field of ${h.target}`);
		else if (h.target) {
			const level = levelName(h.level);
			kept.set(level, [...(kept.get(level) ?? []), shortField(h.target)]);
		}
	}
	for (const [level, fields] of kept)
		phrases.push(
			`keeps ${fields.length > 3 ? `${fields.length} fields` : list(fields)} ${level}`,
		);
	if (more) phrases.push(`holds back ${more} more`);
	return phrases;
}

/** What keeps the agent from the rest of the change, in words: its job, the destination's cap, or that it has none. */
export function heldWords(g: Gain): string {
	const [first] = g.held;
	if (!first) return "";
	if (first.by === "no_job") return "it has no job, so it sees nothing";
	if (first.by === "no_cap")
		return `${g.destination} has no cap, so nothing is sent there`;
	const cap = first.by === "cap";
	const side = cap
		? `${first.policy}, the cap of ${g.destination},`
		: "its job";
	return `${side} ${heldPhrases(g.held, g.more_held, cap).join(", and ")}`;
}

/** What it does not gain beside what it does: `not Document.content: its job keeps it Metadata only`. */
export function notGained(g: Gain): string[] {
	if (gainsNothing(g) || g.kind === "mcp") return [];
	const side = (h: Held) =>
		h.by === "cap" ? `${h.policy}, the cap of ${g.destination},` : "its job";
	const fields = g.held.filter((h) => h.target && h.level !== "none");
	const paths = g.held.filter((h) => h.level === "none");
	const lines = paths.map((h) =>
		h.target
			? `not ${h.target}: ${side(h)} doesn't read it`
			: `no files: ${side(h)} ${h.by === "cap" ? "sends" : "reads"} none`,
	);
	if (fields.length > 3 || g.more_held)
		lines.push(
			`not ${fields.length + g.more_held} other fields: ${heldWords({ ...g, held: fields })}`,
		);
	else
		for (const h of fields)
			lines.push(
				h.target?.includes(".")
					? `not ${shortField(h.target)}: ${side(h)} keeps it ${levelName(h.level)}`
					: `not ${h.target}: ${side(h)} gives no field of it`,
			);
	return lines;
}

/** The marks under an agent: that the cap is its job, and when it sends there, if not always. */
export function marks(g: Gain, cap: string, movedTo?: string | null): string[] {
	const found: string[] = [];
	if (g.by_job) found.push(`${cap} is its job`);
	if (g.sends === "fallback") found.push("only falls back there");
	if (g.sends === "earlier")
		found.push(
			`only in conversations started before it moved${movedTo ? ` to ${movedTo}` : ""}`,
		);
	return found;
}

const rowKey = (g: Gain) => `${g.agent_id} ${g.destination_id}`;
/** What a row gains, without file counts: those change as files come and go. */
const gained = (g: Gain) =>
	JSON.stringify([
		g.fields,
		g.more_fields,
		g.tools,
		g.paths.map((p) => [p.connection_id, p.path, p.job_path]),
	]);

/** The rows of `now` that gain something they did not in `before`, and what changed, in words. */
export function changesSince(
	before: Gain[],
	now: Gain[],
): { fresh: Set<string>; words: string[] } {
	const was = new Map(before.map((g) => [rowKey(g), g]));
	const is = new Map(now.map((g) => [rowKey(g), g]));
	const fresh = new Set<string>();
	const words: string[] = [];
	for (const [key, g] of is) {
		const old = was.get(key);
		if (gainsNothing(g) || (old && gained(old) === gained(g))) continue;
		fresh.add(key);
		words.push(
			!old
				? `${g.agent} now sends to ${g.destination} too.`
				: gainsNothing(old)
					? `${g.agent} would now gain at ${g.destination}.`
					: `What ${g.agent} would gain at ${g.destination} is different.`,
		);
	}
	for (const [key, old] of was) {
		const g = is.get(key);
		if (!gainsNothing(old) && (!g || gainsNothing(g)))
			words.push(`${old.agent} no longer gains at ${old.destination}.`);
	}
	return { fresh, words };
}

export const isFresh = (fresh: Set<string>, g: Gain) => fresh.has(rowKey(g));

export interface Place {
	id: string;
	name: string;
	kind: string;
	isPrivate: boolean;
	/** The agents that send there, the one checked first. */
	rows: Gain[];
}

/** The list by destination: every one the cap is on, with or without an agent, then where it only counts as a job. */
export function places(cap: Policy, gains: Gain[], checked?: string): Place[] {
	const found = new Map<string, Place>();
	for (const a of cap.attached)
		if (a.kind === "cap" && a.connection_id)
			found.set(a.connection_id, {
				id: a.connection_id,
				name: a.name,
				kind: a.destination_kind ?? "llm",
				isPrivate: a.private ?? false,
				rows: [],
			});
	for (const g of gains) {
		const at = found.get(g.destination_id) ?? {
			id: g.destination_id,
			name: g.destination,
			kind: g.kind,
			isPrivate: g.private,
			rows: [],
		};
		found.set(g.destination_id, at);
		if (g.agent_id === checked) at.rows.unshift(g);
		else at.rows.push(g);
	}
	return [...found.values()];
}

/** `for all three`, `for both`: how many destinations one raise reaches. */
const COUNTS = ["", "", "both", "all three", "all four", "all five", "all six"];
export const howMany = (n: number) => COUNTS[n] ?? `all ${n}`;

/** The dialog's line: what the cap is on, whose job it is, and that one raise reaches them all. */
export function reachWords(cap: Policy): string {
	const caps = cap.attached.filter((a) => a.kind === "cap").map((a) => a.name);
	const jobs = cap.attached.filter((a) => a.kind === "job").map((a) => a.name);
	const all = [
		caps.length > 1 && `for ${howMany(caps.length)}`,
		jobs.length &&
			`for ${list(jobs)} wherever ${jobs.length > 1 ? "they send" : "it sends"}`,
	].filter((x) => typeof x === "string");
	return [
		`${cap.name} caps ${list(caps)}.`,
		jobs.length && `It is also the job of ${list(jobs)}.`,
		all.length && `Raising it raises it ${all.join(", and ")}.`,
	]
		.filter(Boolean)
		.join(" ");
}

/** Each set of agents with the destinations they share, in order. */
function together(rows: Gain[]): { agents: Gain[]; to: string[] }[] {
	const at = new Map<string, Gain[]>();
	for (const g of rows)
		at.set(g.destination, [...(at.get(g.destination) ?? []), g]);
	const sets = new Map<string, { agents: Gain[]; to: string[] }>();
	for (const [name, agents] of at) {
		const key = agents.map((a) => a.agent_id).join(" ");
		const set = sets.get(key) ?? { agents, to: [] };
		set.to.push(name);
		sets.set(key, set);
	}
	return [...sets.values()];
}

/** What the agents other than `checked` would start sending to Cloud, in words, and those rows; null when none would. */
export function warning(
	gains: Gain[],
	checked?: string,
): { words: string; rows: Gain[] } | null {
	const rows = gains.filter(
		(g) => !gainsNothing(g) && !g.private && g.agent_id !== checked,
	);
	const carried = rows.filter((g) => g.paths.length || g.fields.length);
	if (!carried.length) return null;
	const what = (set: Gain[]) =>
		list([
			...(set.some((g) => g.fields.length) ? ["these fields"] : []),
			...(set.some((g) => g.paths.length) ? ["these files"] : []),
		]);
	const maybe = (g: Gain) =>
		g.sends !== "always" || g.paths.some((p) => p.files === 0);
	const at = (kind: string, has: "fields" | "paths") =>
		together(carried.filter((g) => g.kind === kind && g[has].length));
	// Files named by an earlier clause, and nothing else, are what "one" means in the next.
	const named =
		carried.some((g) => g.kind === "llm" && g.paths.length) &&
		!carried.some((g) => g.fields.length);
	const said = [
		...together(carried.filter((g) => g.kind === "llm")).map(
			({ agents, to }) => ({
				who: list(agents.map((a) => a.agent)),
				does: `${agents.some(maybe) ? "could" : "would"} start sending ${what(agents)} to ${list(to)}`,
			}),
		),
		...at("mcp", "fields").map(({ agents, to }) => ({
			who: list(agents.map((a) => a.agent)),
			does: `could send these fields in calls to ${list(to)}`,
		})),
		...at("mcp", "paths").map(({ agents, to }) => ({
			who: list(agents.map((a) => a.agent)),
			does: `could call ${list(to)} after reading ${named ? "one" : "one of these files"}, and a call may carry it`,
		})),
	];
	// The same agents twice running are named once: `assistant would …, and could …`.
	const clauses = said.map(({ who, does }, i) =>
		who === said[i - 1]?.who ? does : `${who} ${does}`,
	);
	const cloud = new Set(carried.map((g) => g.destination_id)).size;
	const last =
		cloud === 1
			? "It is Cloud."
			: `${howMany(cloud).replace(/^./, (c) => c.toUpperCase())} are Cloud.`;
	return { words: `${clauses.join(", and ")}. ${last}`, rows: carried };
}
