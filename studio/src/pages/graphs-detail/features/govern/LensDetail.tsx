/**
 * W2 · one lens, read as one object — which is what an auditor is handed.
 *
 * *As someone who has to answer for a run, I want to read what a world allowed
 * in one place, so that "what was this run allowed to see" is a document rather
 * than a composition I compute.*
 *
 * Five layer bands, the cast, and the transaction time. The same shape whether
 * the record is a world or a guardrail, because they **are** one record
 * separated by `kind` (GV1) — a second layout would be the second enforcement
 * path this module exists not to have.
 *
 * Read-only. Authoring is W3/G2 and is not built yet.
 */

import {
	GOVERNED_LAYERS,
	layerSummary,
	rulesInLayer,
} from "@/pages/graphs-detail/features/govern/narrowing";
import type { GovernRule, Lens } from "@/types/govern";
import {
	type CastRole,
	CastTable,
	Eyebrow,
	LayerSection,
	PanelBox,
	RuleRow,
} from "@invana/ui";

function ruleKey(rule: GovernRule, i: number): string {
	return `${rule.match}-${rule.allow ? "a" : "d"}-${i}`;
}

export function LensDetail({ lens }: { lens: Lens }) {
	const hasCast = Object.keys(lens.cast ?? {}).length > 0;

	return (
		<div className="flex min-w-0 flex-col gap-4">
			{/* **Titled `Rules`, not with the lens's name.** This body only ever
			    renders drilled into a drawer, whose header already reads
			    `‹ WORLDS / EU · H1 2026` — repeating the name directly under it
			    spends the first line of a 420px column saying what the line above
			    it said. */}
			<PanelBox
				title="Rules"
				aside={
					lens.as_of
						? `as of ${lens.as_of}`
						: // Null is *now*, and saying so is the point: a reader must not
							// wonder whether a blank means "no time set" or "not loaded".
							"as of now"
				}
			>
				<div className="flex min-w-0 flex-col gap-4 pt-1">
					{GOVERNED_LAYERS.map((layer) => {
						const rules = rulesInLayer(lens, layer);
						return (
							<LayerSection
								key={layer}
								layer={layer}
								summary={layerSummary(lens, layer)}
							>
								{rules.map((rule, i) => (
									<RuleRow
										key={ruleKey(rule, i)}
										match={rule.match}
										allow={rule.allow}
										properties={rule.properties}
										select={rule.select}
										egress={
											rule.egress?.may_send
												? { may_send: rule.egress.may_send }
												: undefined
										}
										readOnly
									/>
								))}
							</LayerSection>
						);
					})}
				</div>
			</PanelBox>

			<PanelBox
				title="Cast"
				aside={hasCast ? undefined : "nothing cast — every role falls through"}
			>
				<div className="pt-1">
					<CastTable
						cast={lens.cast as Partial<Record<CastRole, string>>}
						readOnly
					/>
				</div>
			</PanelBox>

			{lens.kind === "guardrail" ? (
				<Eyebrow>
					In force on every run — a guardrail is not a world you pick
				</Eyebrow>
			) : null}
		</div>
	);
}
