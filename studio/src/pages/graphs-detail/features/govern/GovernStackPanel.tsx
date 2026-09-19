/**
 * **Govern** — one rail icon, one panel, two drawers (GV17 · G32 · G33).
 *
 * `Worlds` over `Guardrails`, stacked, with no panel header above them: the
 * first drawer header is the top of the column, and the breadcrumb already says
 * which panel is open (G16).
 *
 * **Worlds leads and carries the ceiling with it.** A person arrives at Govern
 * to see which world a question can go under, so that list is on top; the
 * guardrails ride above it as a locked strip (W4), which states what is in
 * force without spending a drawer's height on one or two rows. The Guardrails
 * drawer below is where those rules are read in full (G1), and the strip's one
 * control is the way down to it.
 *
 * **One query, split by `kind`.** A guardrail and a world are one record
 * separated by `kind` (GV1), so both drawers read one list rather than two
 * endpoints — a second fetch would be the second enforcement path this module
 * exists not to have.
 *
 * It opens no canvas. A world is the bound the *other* panels run inside, so it
 * hangs over whatever is already drawn.
 */

import { useLensesQuery } from "@/hooks/queries/useGovern";
import { guardrailsDrawerSection } from "@/pages/graphs-detail/features/govern/GuardrailsDrawer";
import { worldsDrawerSection } from "@/pages/graphs-detail/features/govern/WorldsDrawer";
import { useTaskDrawerUi } from "@/pages/graphs-detail/shared/TaskDrawer";
import {
	type GovernDrawer,
	useGovernPanel,
} from "@/pages/graphs-detail/shell/useGovernPanel";
import { PanelStack, type PanelStackHandle } from "@invana/ui";
import { useEffect, useMemo, useRef } from "react";

export interface GovernStackPanelProps {
	username?: string;
	graphSlug?: string;
}

export function GovernStackPanel({
	username,
	graphSlug,
}: GovernStackPanelProps) {
	const govern = useGovernPanel();
	const ui = useTaskDrawerUi();
	const { data, isLoading, error } = useLensesQuery(username, graphSlug);

	const { worlds, guardrails } = useMemo(() => {
		const items = data?.items ?? [];
		return {
			worlds: items.filter((l) => l.kind === "world"),
			guardrails: items.filter((l) => l.kind === "guardrail"),
		};
	}, [data]);

	// The drawer named by `?drawer=` opens with more of the column, and the other
	// keeps enough to read its list. `PanelStack` reads `defaultSize` at
	// **mount**, so this is the opening split only (G35) — after that it is the
	// reader's.
	//
	// **A Graph has one or two guardrails and several worlds**, so the split is
	// not even: an even one spends half the column on a single row.
	const size = (d: GovernDrawer) =>
		d === "worlds"
			? govern.drawer === "worlds"
				? "75%"
				: "55%"
			: govern.drawer === "guardrails"
				? "45%"
				: "25%";

	// A drill-in expands the drawer holding it — the URL now names something to
	// look at, and rendering it into a section that was collapsed makes the click
	// look like it did nothing (G35).
	const stackRef = useRef<PanelStackHandle>(null);
	const focused =
		govern.drawer === "worlds" ? govern.worldId : govern.guardrailId;
	// `focused` is a trigger, not a value: the effect re-runs when the drill-in
	// moves but never reads it.
	// biome-ignore lint/correctness/useExhaustiveDependencies: see above.
	useEffect(() => {
		stackRef.current?.expand(govern.drawer);
	}, [govern.drawer, focused]);

	return (
		<PanelStack
			withHandle
			stackRef={stackRef}
			className="h-full"
			headerHeight={30}
			sections={[
				worldsDrawerSection({
					ui,
					items: worlds,
					guardrails,
					isLoading,
					error,
					worldId: govern.worldId,
					onOpenWorld: govern.openWorld,
					onReadGuardrails: () => govern.focus("guardrails"),
					defaultSize: size("worlds"),
				}),
				guardrailsDrawerSection({
					ui,
					items: guardrails,
					isLoading,
					error,
					guardrailId: govern.guardrailId,
					onOpenGuardrail: govern.openGuardrail,
					defaultSize: size("guardrails"),
				}),
			]}
		/>
	);
}
