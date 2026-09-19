/**
 * G1 · the guardrails in force, and what each one narrows.
 *
 * *As someone accountable for this Graph, I want to read the bound every run
 * is inside — including the ones I did not write — so that working within it is
 * something I can do deliberately rather than by trial and refusal.*
 *
 * **It sits under Worlds**, which is where a person arrives. The ceiling is
 * still read first — the locked strip at the top of that drawer states it (W4)
 * — and this drawer is where its rules are read in full.
 *
 * **Read-only, and every control is absent rather than disabled**
 * ([GR5](../../../../../docs/for-developers/modules/govern/features/guardrails.md)):
 * a bound nobody may read is a bound nobody can work within, so the rules
 * render for everyone — but authoring is G2 and is not built, and a greyed
 * button would promise a screen that does not exist.
 */

import { LensDetail } from "@/pages/graphs-detail/features/govern/LensDetail";
import { LensList } from "@/pages/graphs-detail/features/govern/LensList";
import {
	type TaskDrawerUi,
	taskDrawerSection,
} from "@/pages/graphs-detail/shared/TaskDrawer";
import type { Lens } from "@/types/govern";
import type { PanelStackSection } from "@invana/ui";
import { ShieldCheck } from "lucide-react";

export interface GuardrailsDrawerProps {
	ui: TaskDrawerUi;
	items: Lens[];
	isLoading: boolean;
	error: unknown;
	guardrailId: string | null;
	onOpenGuardrail: (id: string | null) => void;
	defaultSize?: number | string;
}

export function guardrailsDrawerSection({
	ui,
	items,
	isLoading,
	error,
	guardrailId,
	onOpenGuardrail,
	defaultSize,
}: GuardrailsDrawerProps): PanelStackSection {
	const drilled = items.find((l) => l.id === guardrailId) ?? null;

	return taskDrawerSection(
		{
			id: "guardrails",
			label: "Guardrails",
			icon: ShieldCheck,
			// `0` is a fact worth printing: *nothing is set* reads differently from
			// *not loaded yet*, and the count has to read while the drawer is shut.
			count: isLoading ? undefined : `${items.length} in force`,
			trail: drilled?.display_name,
			onBack: () => onOpenGuardrail(null),
			defaultSize,
			children: () =>
				drilled ? (
					<div className="p-2">
						<LensDetail lens={drilled} />
					</div>
				) : (
					<LensList
						items={items}
						isLoading={isLoading}
						error={error}
						selectedId={guardrailId}
						onSelect={(id) => onOpenGuardrail(id)}
						loadingLine="reading what is in force"
						errorTitle="Could not read this Graph's guardrails"
						emptyLine="None set — a run is bounded by whichever world it is asked under, and by nothing above it."
					/>
				),
		},
		ui,
	);
}
