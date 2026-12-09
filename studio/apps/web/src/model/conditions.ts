/**
 * A World's conditions as Studio shows and edits them.
 *
 * | Export | Is |
 * |---|---|
 * | `conditionProperties` | a type's properties a condition may read, each with the ops its range takes, for `ConditionBuilder` |
 * | `describeCondition` | a condition as one line: `any(country in [DE, FR], all(runways ≥ 3, elevation < 500))` |
 *
 * The ops follow the QueryPlan's rule (point takes none, `contains` only text, order only ordered
 * ranges); the engine checks every condition again when the World is saved, and its word is final.
 */
import type { Condition, ConditionOp, ConditionProperty } from "@invana/forms";
import type { components } from "@invana-studio/api-client";

type Property = components["schemas"]["Property"];
type Range = Property["range"];

const EQUAL: ConditionOp[] = ["eq", "ne", "in"];
const ORDER: ConditionOp[] = ["lt", "lte", "gt", "gte"];
const OPS: Record<Range, ConditionOp[]> = {
	string: [...EQUAL, ...ORDER, "contains"],
	enum: EQUAL,
	int: [...EQUAL, ...ORDER],
	float: [...EQUAL, ...ORDER],
	money: [...EQUAL, ...ORDER],
	date: [...EQUAL, ...ORDER],
	datetime: [...EQUAL, ...ORDER],
	bool: EQUAL,
	point: [],
};
const KIND: Partial<Record<Range, ConditionProperty["kind"]>> = {
	int: "number",
	float: "number",
	money: "number",
	bool: "boolean",
};

/** The properties a condition may read: one value each, and a range that takes an op. */
export function conditionProperties(
	properties: Property[],
): ConditionProperty[] {
	return properties
		.filter((p) => !p.multivalued && OPS[p.range].length > 0)
		.map((p) => ({ name: p.name, ops: OPS[p.range], kind: KIND[p.range] }));
}

const SYMBOL: Record<ConditionOp, string> = {
	eq: "=",
	ne: "≠",
	lt: "<",
	lte: "≤",
	gt: ">",
	gte: "≥",
	in: "in",
	contains: "contains",
};

/** ``c`` as one line, groups as ``all(…)`` and ``any(…)``. */
export function describeCondition(c: Condition): string {
	if ("all" in c) return `all(${c.all.map(describeCondition).join(", ")})`;
	if ("any" in c) return `any(${c.any.map(describeCondition).join(", ")})`;
	const value = Array.isArray(c.value)
		? `[${c.value.join(", ")}]`
		: String(c.value);
	return `${c.property} ${SYMBOL[c.op]} ${value}`;
}
