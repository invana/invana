/**
 * The form fields for a connector kind, read from the JSON Schema the engine
 * sends, so a new kind needs no Studio change. A setting with an `enum` is a
 * choice, a boolean a switch, an integer a number; the rest are text. Values
 * are held as text either way, and the engine's settings model converts them.
 */
import type { ConnectorDetail } from "./queries";

export interface FieldSpec {
	name: string;
	title: string;
	description?: string;
	required: boolean;
	secret: boolean;
	initial: string;
	control: "text" | "number" | "choice" | "switch";
	options: string[]; // a choice's values
}

interface Property {
	title?: string;
	description?: string;
	default?: unknown;
	type?: string;
	enum?: unknown[];
}

function controlOf(property: Property): FieldSpec["control"] {
	if (property.enum) return "choice";
	if (property.type === "boolean") return "switch";
	if (property.type === "integer" || property.type === "number")
		return "number";
	return "text";
}

export function fieldsOf(kind: ConnectorDetail): FieldSpec[] {
	const schema = kind.config_schema as {
		properties?: Record<string, Property>;
		required?: string[];
	};
	return Object.entries(schema.properties ?? {}).map(([name, property]) => ({
		name,
		title: property.title ?? name,
		description: property.description,
		required: schema.required?.includes(name) ?? false,
		secret: kind.secret_fields.includes(name),
		control: controlOf(property),
		options: (property.enum ?? []).map(String),
		initial:
			property.default === undefined || property.default === null
				? ""
				: String(property.default),
	}));
}
