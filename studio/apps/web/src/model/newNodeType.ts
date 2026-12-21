import { newProperty } from "./queries";

/**
 * The `add-node` draft edit's body for a new node type: approved, concrete,
 * no tags, and an `id` key property to start from. The New node type dialog
 * and the board's name-it-on-the-card flow both stage it, so it is said here.
 *
 * @param name The type's name, already trimmed.
 * @param label Its label in the database; `null` (the default) means the name.
 */
export function newNodeType(name: string, label: string | null = null) {
	return {
		name,
		label,
		description: "",
		abstract: false,
		status: "approved" as const,
		tags: [],
		properties: [newProperty({ name: "id", key: true, required: true })],
	};
}
