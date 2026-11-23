/** A property's flags in one line, as the tables show them: `key · required · unique`. */
import type { Property } from "./queries";

export const describe = {
	flags(p: Property): string {
		const on = (
			[
				["key", p.key],
				["required", p.required],
				["unique", p.unique],
				["many", p.multivalued],
			] as const
		)
			.filter(([, set]) => set)
			.map(([name]) => name);
		return on.length ? on.join(" · ") : "—";
	},

	/** What publishing creates for a property: a key or unique one gets a constraint, which is its range index too. */
	index(p: Property): string {
		const unique = Boolean(p.key || p.unique);
		const index = p.index && p.index !== "none" ? p.index : null;
		const parts = [
			...(unique ? ["unique constraint"] : []),
			...(index && !(unique && index === "range") ? [index] : []),
		];
		return parts.length ? parts.join(" · ") : "—";
	},
};
