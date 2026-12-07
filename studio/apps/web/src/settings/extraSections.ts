/**
 * Which provided Settings sections a person sees: the merge rule behind `web/settings`, kept free of React so it is
 * tested on its own.
 */

/** What the rule reads of a provided section: its key and for whom it shows. */
export type ProvidedSection<U> = {
	key: string; // unique within Settings
	visible: (user: U) => boolean; // whether the signed-in person sees it
};

/**
 * The provided `sections` that `user` sees, in the order given: one whose key is among Invana's `own` keys is dropped,
 * so a composing app can add sections but never replace or hide Invana's.
 */
export function extraSections<U, S extends ProvidedSection<U>>(
	own: readonly string[],
	sections: readonly S[],
	user: U,
): S[] {
	return sections.filter((s) => !own.includes(s.key) && s.visible(user));
}
