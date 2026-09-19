/**
 * The **Flow** tab — a skill's plan, drawn in the six layers it will touch
 * ([SK16](docs/for-developers/modules/skills/features/authoring-a-skill.md)).
 *
 * One view, not two. A node graph beside a layer strip would be two drawings of
 * one plan to keep in step, and the strip answers the question this surface is
 * actually asked: *what will this playbook engage?* It is the same six bands as
 * the run dashboard, read in the other tense — **declared** here, **touched**
 * there.
 *
 * The band comes from the engine, on the node. Deriving it here from `task`
 * would be a second copy of the catalogue's `bound`, in a language that cannot
 * see it.
 */

import type { SkillLayer, SkillPlanNode, SkillPlanRead } from "@/types/skills";
import { Badge, EmptyState, Spinner } from "@invana/ui";
import { Workflow } from "lucide-react";

/** The strip's order — and `cache`, which no catalogue entry spends yet. */
const BANDS: SkillLayer[] = [
	"graph data",
	"llm",
	"third party",
	"cache",
	"human",
	"agent",
];

const DOT: Record<SkillLayer, string> = {
	"graph data": "bg-success",
	llm: "bg-info",
	"third party": "bg-warning",
	cache: "bg-muted-foreground",
	human: "bg-destructive",
	agent: "bg-muted-foreground",
};

const BAND_HINT: Record<SkillLayer, string> = {
	"graph data": "reads or writes the graph",
	llm: "spends a model call",
	"third party": "leaves the Graph",
	cache: "nothing spends it yet",
	human: "a person does it",
	agent: "the runtime, on what it already holds",
};

export function SkillFlowTab({
	plan,
	loading,
}: {
	plan: SkillPlanRead | undefined;
	loading: boolean;
}) {
	if (loading) return <Spinner />;
	if (!plan)
		return (
			<div className="p-4">
				<EmptyState
					icon={<Workflow className="size-6" />}
					title="No plan to draw"
					description="Every version owns exactly one plan. If this one has none, something wrote a version without drawing it — which the engine does not allow."
				/>
			</div>
		);

	const touched = new Set(plan.nodes.map((n) => n.layer));

	return (
		<div className="pb-3">
			<div className="flex items-center gap-1.5 border-b px-3 py-1.5">
				<span className="text-sm text-muted-foreground">
					{plan.nodes.length} step{plan.nodes.length === 1 ? "" : "s"} ·{" "}
					{touched.size} of 6 layers
				</span>
				<Badge variant="secondary" className="ml-auto">
					{plan.origin}
				</Badge>
			</div>

			{BANDS.map((band) => {
				const nodes = plan.nodes.filter((n) => n.layer === band);
				const dim = nodes.length === 0;
				return (
					<div
						key={band}
						className={`flex min-h-9 items-start gap-2 border-b px-3 py-1.5 ${
							dim ? "opacity-45" : ""
						}`}
					>
						<span className="flex w-28 shrink-0 items-center gap-1.5 pt-0.5">
							<span className={`size-2 rounded-xs ${DOT[band]}`} />
							<span className="truncate text-sm">{band}</span>
						</span>
						{dim ? (
							<span className="pt-0.5 text-sm text-muted-foreground">
								{BAND_HINT[band]}
							</span>
						) : (
							<span className="flex min-w-0 flex-1 flex-wrap gap-1">
								{nodes.map((node) => (
									<NodeChip key={node.id} node={node} />
								))}
							</span>
						)}
					</div>
				);
			})}

			<p className="px-3 py-2 text-sm text-muted-foreground">
				Declared, not touched. This is what the playbook <b>will</b> engage, and
				a run's own strip says what it did. Binding it to an agent whose
				envelope forbids one of these steps is refused at bind time, naming the
				step — the world half of that check is not built yet, and a refusal says
				which grounds it read.
			</p>
		</div>
	);
}

/** One node: what it runs, and the sentence it was drawn from. */
function NodeChip({ node }: { node: SkillPlanNode }) {
	return (
		<span
			className="inline-flex max-w-full items-center gap-1 rounded-xs border px-1.5 py-0.5"
			title={node.source_span ?? undefined}
		>
			<span className="truncate font-mono text-sm">
				{node.task || node.label || node.id}
			</span>
			{node.form === "human" ? (
				<Badge variant="outline" className="shrink-0">
					a person
				</Badge>
			) : null}
		</span>
	);
}
