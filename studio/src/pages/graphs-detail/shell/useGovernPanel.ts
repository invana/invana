import { useDrawerStack } from "@/pages/graphs-detail/shell/useDrawerStack";
import { useCallback } from "react";

// **Govern** is one rail icon over a stack of two drawers
// (govern/spec.md GV17, graph-detail-page.md G32 · G33). A guardrail belongs
// beside the worlds it bounds, and the two are one record separated by `kind`
// (GV1) — so they are two drawers of one panel rather than two panels, and
// neither is a tab of Graph settings.
//
// **Worlds leads**, as the stack's rule says: the top drawer is the question a
// person arrives with, and they arrive at Govern to see which world a question
// can go under. The ceiling still reads first — it is the locked strip at the
// top of the Worlds drawer (W1 · W4), which states what the guardrails narrow
// without spending a drawer's height on one or two rows. The Guardrails drawer
// below it is where those rules are read in full (G1).
export type GovernDrawer = "worlds" | "guardrails";

export const GOVERN_DRAWERS: readonly GovernDrawer[] = ["worlds", "guardrails"];

// One key per drawer, named for the record rather than for the drawer, so a
// link says what it opens. Both name a `Lens` id — they are one table — but a
// guardrail and a world are never drilled into at the same time in the same
// key, because reading one is not reading the other.
const GOVERN_DETAIL_PARAM: Record<GovernDrawer, string> = {
	worlds: "world",
	guardrails: "guardrail",
};

/**
 * URL-backed state for the Govern panel's two drawers.
 *
 * - `drawer` — which drawer holds the height. Defaults to `worlds`.
 * - `guardrailId` · `worldId` — what is drilled into, per drawer.
 * - `focus(d)` — give a drawer the height.
 * - `openGuardrail` / `openWorld` — drill in; `null` goes back to the list.
 */
export function useGovernPanel() {
	const stack = useDrawerStack<GovernDrawer>({
		drawers: GOVERN_DRAWERS,
		detailParam: GOVERN_DETAIL_PARAM,
	});

	const openGuardrail = useCallback(
		(id: string | null) => stack.open("guardrails", id),
		[stack.open],
	);
	const openWorld = useCallback(
		(id: string | null) => stack.open("worlds", id),
		[stack.open],
	);

	return {
		drawer: stack.drawer,
		focus: stack.focus,
		guardrailId: stack.detail.guardrails,
		worldId: stack.detail.worlds,
		openGuardrail,
		openWorld,
	};
}
