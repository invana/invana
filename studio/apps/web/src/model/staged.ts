/**
 * What a draft stages on one type, worded once for every place that shows it:
 * the Types table's **In the draft**, the tree's dot on a changed type, and
 * the board's `added` / `changed` mark on a type's card.
 */
import type { Change } from "./queries";

/** The draft's changes to `name` (a type) and its properties. */
export const changesTo = (staged: Change[] | undefined, name: string) =>
	staged?.filter((c) => c.where === name || c.where.startsWith(`${name}.`)) ??
	[];

/** `dist: int → float`, `timezone added`, `2 properties changed`; null when nothing is staged. */
export function stagedText(changes: Change[]): string | null {
	if (changes.length === 0) return null;
	if (changes.length > 1)
		return changes.every((c) => c.target === "property")
			? `${changes.length} properties changed`
			: `${changes.length} changes`;
	const [c] = changes;
	if (c.target !== "property") return c.kind;
	const name = c.where.split(".").at(-1) ?? c.where;
	if (c.kind === "changed")
		return `${name}: ${c.before ?? "—"} → ${c.after ?? "—"}`;
	return `${name} ${c.kind}`;
}

/**
 * The board's mark for `name` (a type) in a draft: `added` when the draft adds
 * the type, `changed` when it changes the type or any of its properties, else
 * `null`. Read off the engine's staged changes, nothing counted here.
 */
export function changeOf(
	staged: Change[] | undefined,
	name: string,
): "added" | "changed" | null {
	const changes = changesTo(staged, name);
	if (changes.length === 0) return null;
	const own = changes.find((c) => c.target === "node_type" && c.where === name);
	if (own?.kind === "added") return "added";
	if (own?.kind === "removed") return null;
	return "changed";
}
