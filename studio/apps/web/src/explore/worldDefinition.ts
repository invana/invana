/**
 * A World as the kit's `WorldDefinition` shows it: the engine's `WorldOut` (or the Default World, which is
 * not stored), the record counts it holds and the Graph's model count, worded for the board's World chip.
 *
 * Studio words what the engine answered and counts nothing: the counts are the engine's, a field the
 * engine marks gone is shown gone, and a row a World does not use is left out, so the chip draws none.
 *
 * | `WorldOut` | Row |
 * |---|---|
 * | `models` | Sees, with "x of N models" while it sees fewer than the Graph has |
 * | `hidden` | Leaves out |
 * | `window_from` · `window_to` + `fields` (time) | Time, its fields on a second line |
 * | `bbox` · `regions` + `fields` (region) | Place: a box on the map, regions, their fields |
 * | `include_missing` | Missing, when any filter is set |
 * | Lens types no filter reads | Not filtered |
 * | `conditions` | Where, as all / any trees |
 * | `neighbourhood` | Around · Reach |
 * | `broken` | the Broken warning, and "Fix in Model" |
 */

import type { Condition } from "@invana/forms";
import type { ConditionTree, WorldDefinitionData } from "@invana/ui";
import type { components } from "@invana-studio/api-client";
import { useMemo } from "react";
import { useRecordCounts } from "@/graphdata/queries";
import { describeCondition } from "@/model/conditions";
import { useModels, useWorld, type WorldInfo } from "@/model/queries";
import { ACTIONS } from "./toKit";
import { DEFAULT_WORLD } from "./world";

type TypeCount = components["schemas"]["TypeCount"];

/** How many of the largest types the "Holds" line names. */
const HOLDS_TYPES = 3;

/** `AirRoutes.airport` → `airport`: the definition names types as the board does. */
const short = (key: string) => key.split(".").slice(1).join(".") || key;

const plural = (n: number, one: string, many = `${one}s`) =>
	`${n.toLocaleString()} ${n === 1 ? one : many}`;

const DAY = new Intl.DateTimeFormat(undefined, {
	day: "numeric",
	month: "short",
	year: "numeric",
	timeZone: "UTC",
});

/** The window as a range of days in UTC: `1 Oct – 31 Dec 2026`, `from 1 Jan 2026`, `until 31 Dec 2024`. */
function windowOf(from: string | null, to: string | null): string {
	if (from && to) return DAY.formatRange(new Date(from), new Date(to));
	if (from) return `from ${DAY.format(new Date(from))}`;
	return `until ${DAY.format(new Date(to as string))}`;
}

/** What a World holds, as the engine counted it: its largest types, then how many more. */
function holdsOf(counts: TypeCount[] | undefined): string | undefined {
	if (!counts?.length) return undefined;
	const largest = [...counts].sort((a, b) => b.count - a.count);
	const named = largest
		.slice(0, HOLDS_TYPES)
		.map((c) => `${c.count.toLocaleString()} ${short(c.type)}`);
	const more = largest.length - HOLDS_TYPES;
	return `Holds ${named.join(" · ")}${more > 0 ? ` · ${plural(more, "more type")}` : ""}`;
}

/** A stored condition as the kit's tree: a filter is a line, all / any a group. */
function conditionOf(c: Condition): ConditionTree {
	if ("all" in c) return { op: "all", children: c.all.map(conditionOf) };
	if ("any" in c) return { op: "any", children: c.any.map(conditionOf) };
	return { text: describeCondition(c) };
}

/** Each type's fields of `kinds`, worded `airport by opened` or `route by valid_from – valid_to (overlap)`. */
function fieldsOf(
	world: WorldInfo,
	kinds: string[],
	gone: Set<string>,
): string | undefined {
	const byType = new Map<string, Record<string, string>>();
	for (const f of world.fields) {
		if (!kinds.includes(f.field)) continue;
		const key = `${f.model}.${f.type}`;
		const name = gone.has(`${key}.${f.property}`)
			? `${f.property} (gone)`
			: f.property;
		byType.set(key, { ...byType.get(key), [f.field]: name });
	}
	const lines = [...byType].map(([key, f]) => {
		const by = f.time_start
			? `${f.time_start} – ${f.time_end} (overlap)`
			: (f.time ?? f.region);
		return `${short(key)} by ${by}`;
	});
	return lines.length ? lines.join(" · ") : undefined;
}

/** The Lens types a filter cannot read, each list with why: `country, continent · no time field`. */
function unfilteredOf(world: WorldInfo): WorldDefinitionData["unfiltered"] {
	const types = world.lens.models.flatMap((m) => [
		...(m.active_version?.node_types ?? []).map((t) => ({
			key: `${m.name}.${t.name}`,
			geo: !!t.geo,
		})),
		...(m.active_version?.edge_types ?? []).map((t) => ({
			key: `${m.name}.${t.name}`,
			geo: false,
		})),
	]);
	const fields = new Map(world.filters.map((f) => [f.type, f.fields]));
	const left: { types: string[]; why: string }[] = [];
	if (world.window_from || world.window_to)
		left.push({
			types: types
				.filter((t) => {
					const f = fields.get(t.key) ?? {};
					return !f.time && !f.time_start;
				})
				.map((t) => short(t.key)),
			why: "no time field",
		});
	if (world.bbox)
		left.push({
			types: types.filter((t) => !t.geo).map((t) => short(t.key)),
			why: "no geo",
		});
	if (world.regions.length)
		left.push({
			types: types
				.filter((t) => !fields.get(t.key)?.region)
				.map((t) => short(t.key)),
			why: "no region field",
		});
	const some = left.filter((l) => l.types.length);
	if (!some.length) return undefined;
	if (some.length === 1)
		return { value: some[0].types.join(", "), note: some[0].why };
	return {
		value: some.map((l) => `${l.types.join(", ")} (${l.why})`).join(" · "),
	};
}

/** The Default World: not stored, it sees every model and filters nothing. */
export function defaultWorldDefinition(
	graph: string,
	counts: TypeCount[] | undefined,
): WorldDefinitionData {
	return {
		name: "Default",
		description: "Every model, filters nothing",
		holds: holdsOf(counts),
		sees: { value: `every model of ${graph}`, note: "and any added later" },
		action: { id: ACTIONS.openWorld, label: "Worlds in Model" },
	};
}

/** A stored World as the kit shows it; `models` is how many models the Graph has. */
export function worldDefinition(
	world: WorldInfo,
	counts: TypeCount[] | undefined,
	models: number | undefined,
): WorldDefinitionData {
	const gone = new Set(world.broken);
	const window = !!(world.window_from || world.window_to);
	const filtered = window || !!world.bbox || world.regions.length > 0;
	const n = world.neighbourhood;
	const conditions = Object.entries(world.conditions);
	const [south, west, north, east] = world.bbox ?? [];
	return {
		name: world.name,
		description: world.description || undefined,
		holds: holdsOf(counts),
		warning: world.broken.length
			? {
					kind: "broken",
					title: `${world.broken.join(", ")} ${world.broken.length === 1 ? "is" : "are"} gone`,
					message:
						"after a publish. Every read in this World is refused until a field is picked again.",
				}
			: undefined,
		sees: {
			value: world.models.length ? world.models.join(" · ") : "no models",
			note:
				models && world.models.length < models
					? `${world.models.length} of ${plural(models, "model")}`
					: undefined,
		},
		leavesOut: world.hidden.length
			? {
					value: world.hidden.map((h) => `${h.model}.${h.type}`).join(" · "),
					note: world.hidden.some((h) => h.kind === "node")
						? "and their edges"
						: undefined,
				}
			: undefined,
		time: window
			? {
					window: windowOf(world.window_from, world.window_to),
					note: "UTC",
					fields: fieldsOf(world, ["time", "time_start", "time_end"], gone),
				}
			: undefined,
		place:
			world.bbox || world.regions.length
				? {
						box: world.bbox ? { west, south, east, north } : undefined,
						regions: world.regions.length ? world.regions : undefined,
						fields: fieldsOf(world, ["region"], gone),
					}
				: undefined,
		missing: filtered
			? world.include_missing
				? "kept: a record with no value stays in"
				: "dropped: a record with no value is out"
			: undefined,
		unfiltered: filtered ? unfilteredOf(world) : undefined,
		where: conditions.length
			? conditions.map(([type, c]) => ({
					type: short(type),
					condition: conditionOf(c as Condition),
				}))
			: undefined,
		around: n
			? {
					value: `${short(n.seed.type)}${n.seed.where ? ` where ${describeCondition(n.seed.where as Condition)}` : ""}`,
				}
			: undefined,
		reach: n
			? {
					value: [
						plural(n.hops, "hop"),
						n.direction === "both" ? "both ways" : n.direction,
						`over ${n.via.map(short).join(", ")}`,
					].join(" · "),
				}
			: undefined,
		action: {
			id: ACTIONS.openWorld,
			label: world.broken.length ? "Fix in Model" : "Open this World in Model",
		},
	};
}

/**
 * The definition of the World `world` reads in, for its chip: the stored World with the Graph's
 * model count, or the Default World; both with the records the engine counts in it. Undefined
 * until the World is read. The same object until one of those changes, so a page can hand it on.
 */
export function useWorldDefinition(
	graph: string,
	world: string | undefined,
): WorldDefinitionData | undefined {
	const stored = !!world && world !== DEFAULT_WORLD;
	const info = useWorld(graph, world ?? "", stored);
	const counts = useRecordCounts(graph, world).data;
	const models = useModels(graph).data?.length;
	return useMemo(() => {
		if (!world) return undefined;
		if (!stored) return defaultWorldDefinition(graph, counts);
		return info.data ? worldDefinition(info.data, counts, models) : undefined;
	}, [graph, world, stored, info.data, counts, models]);
}
