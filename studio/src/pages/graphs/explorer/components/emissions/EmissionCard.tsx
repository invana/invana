/**
 * The emission card and its header
 * (docs/for-developers/modules/ask/features/the-answer-surface.md).
 *
 * Every emission a reader sees is this card: a 24px header — `kind` ·
 * `template@version` · `cite · N records` — over a body chosen by kind (AS8).
 * The header is the same component wherever an emission appears — the thread, a
 * task result, a scheduled answer (Ask K8) — which is why it knows nothing about
 * sessions or messages: it takes an `Emission` and nothing else.
 *
 * The template segment is absent until a projection chooses the rendering
 * (AS9). Nothing is defaulted in so the row looks complete.
 */

import { cn } from "@invana/ui";
import type { Emission } from "../../../../../types/emission";
import {
	ChartBody,
	EmptyBody,
	MetricBody,
	ProseBody,
	SubgraphBody,
	TableBody,
} from "./EmissionBodies";

function EmissionHeader({ emission }: { emission: Emission }) {
	const { template, citation } = emission;
	return (
		<div className="flex h-6 items-center justify-between gap-2 border-b border-border bg-muted/50 px-2 text-[11px] leading-none">
			<div className="flex min-w-0 items-center gap-1.5">
				<span className="font-medium text-foreground">{emission.kind}</span>
				{template && (
					<span className="truncate text-muted-foreground">
						{template.name}@{template.version}
					</span>
				)}
			</div>
			{/* Not a link yet: resolving a citation to its records is 3.7's trace,
			    which is not built. The count is the part that is true today. */}
			<span className="shrink-0 whitespace-nowrap text-muted-foreground">
				cite · {citation.recordCount.toLocaleString()}{" "}
				{citation.recordCount === 1 ? "record" : "records"}
			</span>
		</div>
	);
}

function EmissionBody({ emission }: { emission: Emission }) {
	switch (emission.kind) {
		case "table":
			return <TableBody emission={emission} />;
		case "subgraph":
			return <SubgraphBody emission={emission} />;
		case "metric":
			return <MetricBody emission={emission} />;
		case "chart":
			return <ChartBody emission={emission} />;
		case "prose":
			return <ProseBody emission={emission} />;
		case "empty":
			return <EmptyBody emission={emission} />;
	}
}

export function EmissionCard({
	emission,
	className,
}: {
	emission: Emission;
	className?: string;
}) {
	return (
		<div
			// The kind is on the element because it is what an end-to-end test
			// asserts: which shape the answer took, not what the text says.
			data-testid="emission"
			data-emission-kind={emission.kind}
			className={cn(
				"overflow-hidden rounded-md border border-border bg-card",
				className,
			)}
		>
			<EmissionHeader emission={emission} />
			<EmissionBody emission={emission} />
		</div>
	);
}

/** An answer's emissions, in the order the steps produced them (AS1, C2). */
export function EmissionList({ emissions }: { emissions: Emission[] }) {
	if (emissions.length === 0) return null;
	return (
		<div className="flex flex-col gap-2">
			{emissions.map((emission) => (
				<EmissionCard key={emission.seq} emission={emission} />
			))}
		</div>
	);
}
