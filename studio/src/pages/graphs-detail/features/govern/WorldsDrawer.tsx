/**
 * W1 · the worlds a question can be asked under, and W2 · one of them read in
 * full.
 *
 * *As someone about to ask a question of this Graph, I want to see which worlds
 * I can put it under and what each one narrows, so that picking a bound is a
 * comparison rather than a memory test.*
 *
 * It **leads the stack**, and carries the ceiling with it: the guardrails are a
 * locked strip at the top of the list (W4), so every world is read as *narrower
 * than this* rather than as the whole bound. The Guardrails drawer below is
 * where those rules are read in full (GV17).
 *
 * Read-only. Authoring is W3 and is not built yet.
 */

import { GuardrailsStrip } from "@/pages/graphs-detail/features/govern/GuardrailsStrip";
import { LensDetail } from "@/pages/graphs-detail/features/govern/LensDetail";
import { LensList } from "@/pages/graphs-detail/features/govern/LensList";
import {
	type TaskDrawerUi,
	taskDrawerSection,
} from "@/pages/graphs-detail/shared/TaskDrawer";
import type { Lens } from "@/types/govern";
import type { PanelStackSection } from "@invana/ui";
import { Globe } from "lucide-react";

export interface WorldsDrawerProps {
	ui: TaskDrawerUi;
	items: Lens[];
	/** The ceiling, for the locked strip above the list. */
	guardrails: Lens[];
	isLoading: boolean;
	error: unknown;
	worldId: string | null;
	onOpenWorld: (id: string | null) => void;
	/** Give the Guardrails drawer the height — the strip's one control. */
	onReadGuardrails: () => void;
	defaultSize?: number | string;
}

export function worldsDrawerSection({
	ui,
	items,
	guardrails,
	isLoading,
	error,
	worldId,
	onOpenWorld,
	onReadGuardrails,
	defaultSize,
}: WorldsDrawerProps): PanelStackSection {
	const drilled = items.find((l) => l.id === worldId) ?? null;

	return taskDrawerSection(
		{
			id: "worlds",
			label: "Worlds",
			icon: Globe,
			count: isLoading ? undefined : `${items.length} to pick from`,
			trail: drilled?.display_name,
			onBack: () => onOpenWorld(null),
			defaultSize,
			children: () =>
				drilled ? (
					<div className="p-2">
						<LensDetail lens={drilled} />
					</div>
				) : (
					<div className="flex min-w-0 flex-col">
						{/* The strip shows even when there are no worlds (W1's empty
						    seam): what is in force does not depend on anyone having
						    written a world. It is absent only when the Graph has no
						    guardrail at all, which the Guardrails drawer states in a
						    sentence of its own. */}
						{guardrails.length ? (
							<div className="p-2 pb-0">
								<GuardrailsStrip
									guardrails={guardrails}
									onRead={onReadGuardrails}
								/>
							</div>
						) : null}
						<LensList
							items={items}
							isLoading={isLoading}
							error={error}
							selectedId={worldId}
							onSelect={(id) => onOpenWorld(id)}
							loadingLine="reading this Graph's worlds"
							errorTitle="Could not read this Graph's worlds"
							emptyLine="None yet — a question sees the whole model, inside the guardrails above."
						/>
					</div>
				),
		},
		ui,
	);
}
