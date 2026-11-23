/**
 * The form fields for a connector kind, read from the JSON Schema the engine
 * sends, so a new kind needs no Studio change.
 */
import type { ConnectorDetail } from "./queries";

export interface FieldSpec {
	name: string;
	title: string;
	description?: string;
	required: boolean;
	secret: boolean;
	initial: string;
}

interface Property {
	title?: string;
	description?: string;
	default?: unknown;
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
		initial:
			property.default === undefined || property.default === null
				? ""
				: String(property.default),
	}));
}
