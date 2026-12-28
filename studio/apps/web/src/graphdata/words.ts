/**
 * How Graph Data words what the engine says in codes: how a load came, the
 * verb its page opens with, a refusal's reason, a step's name, the record
 * tools a load used. One place, so Loads, a load and Upload read alike.
 */
import type { LoadView } from "./queries";

type How = LoadView["how"];

/** How a load came, as the Loads table's How column says it. */
export const HOW: Record<How, string> = {
	upload: "Upload",
	connection: "From a connection",
	fix: "Fixed by hand",
	add: "Added by hand",
	merge: "Merge",
	undo: "Undo",
};

/** How a later load wrote a value, as a change's Since says it: `fixed by hand · 11:20`. */
export const WROTE: Record<How, string> = {
	upload: "uploaded",
	connection: "loaded from a connection",
	fix: "fixed by hand",
	add: "added by hand",
	merge: "merged",
	undo: "undone",
};

/** The words a load's page opens its line with, before the type: `Uploaded into AirRoutes › airport`. */
export const VERB: Record<How, string> = {
	upload: "Uploaded into",
	connection: "Loaded from a connection into",
	fix: "Fixed by hand in",
	add: "Added by hand into",
	merge: "Merged in",
	undo: "Undid a load of",
};

/** A refusal's code as a reason; the property, when the refusal names one, goes before it. */
export const CODES: Record<string, string> = {
	"row.no_key": "the key is empty",
	"row.repeated_key": "the key is on an earlier row",
	"value.required": "a required value is empty",
	"value.range": "a value does not read as its range",
	"value.enum": "a value is not one of its values",
	"value.min": "a value is below its minimum",
	"value.max": "a value is above its maximum",
	"value.unique": "a unique value is held by another record",
	"edge.no_endpoint": "an end names no record",
	"edge.several": "several edges join the two records already",
	"row.no_record": "no record has the key",
	"row.key_held": "a record holds the key already",
	"row.key_fixed": "the key would change",
	"value.changed_since": "a value changed since it was shown",
};

/** What a column's refused rows were refused for, said of the column's own value: `not a whole number`. */
export const COLUMN_CODES: Record<string, string> = {
	"row.no_key": "empty, and it is the key",
	"row.repeated_key": "a key on an earlier row",
	"value.required": "empty, and it is required",
	"value.range": "not its range",
	"value.enum": "not one of its values",
	"value.min": "below its minimum",
	"value.max": "above its maximum",
	"value.unique": "held by another record",
	"edge.no_endpoint": "names no record",
	"edge.several": "joined by several edges already",
};

/** What a value of each range is, as a refusal says it: `not a whole number`. */
export const RANGE_WORDS: Record<string, string> = {
	string: "text",
	int: "a whole number",
	float: "a number",
	bool: "true or false",
	date: "a date",
	datetime: "a date and time",
	point: "a point",
	money: "an amount of money",
	enum: "one of its values",
};

/**
 * One reason rows were refused, in words: `runways is not a whole number`,
 * `code, the key, is empty`. `rangeOf` names a property's range; `key` is the
 * type's key property.
 */
export function reasonOf(
	reason: { code: string; property: string | null },
	rangeOf: (property: string) => string | undefined,
	key?: string,
): string {
	const { code, property } = reason;
	if (code === "row.no_key") return `${key ?? "the key"}, the key, is empty`;
	if (code === "row.repeated_key")
		return `${key ?? "the key"} is on an earlier row`;
	if (!property) return CODES[code] ?? code;
	if (code === "value.range") {
		const range = rangeOf(property);
		return `${property} is not ${range ? (RANGE_WORDS[range] ?? `a ${range}`) : "its range"}`;
	}
	if (code === "value.required") return `${property} is empty, and required`;
	if (code === "value.enum") return `${property} is not one of its values`;
	if (code === "value.min") return `${property} is below its minimum`;
	if (code === "value.max") return `${property} is above its maximum`;
	if (code === "value.unique") return `${property} is held by another record`;
	if (code === "value.changed_since")
		return `${property} changed since it was shown`;
	return `${property}: ${CODES[code] ?? code}`;
}

/** A load's steps by the engine's name, in words. */
export const STEPS: Record<string, string> = {
	received: "File received",
	read: "Rows read",
	mapped: "Columns mapped",
	checked: "Checked",
	written: "Written",
	counted: "Counts refreshed by the engine",
};

/** The record tools a load used, from what it did: `create_records and update_records`; empty before it ran. */
export function toolsOf(load: LoadView): string {
	const used =
		load.how === "merge"
			? ["create_records", "update_records", "delete_records"]
			: load.how === "fix"
				? ["update_records"]
				: load.how === "add"
					? ["create_records"]
					: [
							...(load.created ? ["create_records"] : []),
							...(load.updated ? ["update_records"] : []),
						];
	if (used.length < 2) return used.join("");
	return `${used.slice(0, -1).join(", ")} and ${used.at(-1)}`;
}

/** A size in bytes as a reader says it: `412 KB`, `3.2 MB`. */
export function sized(bytes: number): string {
	if (bytes < 1024) return `${bytes} B`;
	if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
	return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** Property names that name a record, in the order they are preferred. */
const NAMING = ["name", "title", "label", "desc", "description"];

/**
 * The property that names a type's records, as a record's page, Fix values
 * and Merge show it beside the key: one called `name`, `title`, `label`,
 * `desc` or `description`, in that order; else the first `string` property
 * after the key.
 */
export function nameProperty<
	P extends { name: string; key?: boolean; range: string },
>(properties: P[]): P | undefined {
	const texts = properties.filter((p) => !p.key && p.range === "string");
	for (const name of NAMING) {
		const found = texts.find((p) => p.name.toLowerCase() === name);
		if (found) return found;
	}
	return texts[0];
}
