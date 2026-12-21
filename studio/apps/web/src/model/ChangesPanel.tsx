/**
 * The global board's Changes panel, on the rail's ±: every model with an open draft and what that
 * draft stages (the engine's draft check, the list Review and publish opens with), each with a link
 * to review it. The bottom draft bar stays; this is the same drafts read in place.
 */
import { Badge, Button, Eyebrow, Spinner } from "@invana/ui";
import { Link, useParams } from "react-router";
import { modelPaths } from "./paths";
import { useDraftCheck, useGlobalModel } from "./queries";

/** A staged change's kind, as the publish dialog colours it. */
const KIND_TONE = {
	added: "success",
	changed: "warning",
	removed: "destructive",
} as const;

function Draft({
	graph,
	model,
	version,
}: {
	graph: string;
	model: string;
	version: number;
}) {
	const check = useDraftCheck(graph, model, true);
	return (
		<section className="flex flex-col gap-2">
			<div className="flex min-w-0 items-center justify-between gap-2">
				<Eyebrow className="min-w-0 truncate">
					{model} · v{version} · {check.data?.staged.length ?? "…"} staged
				</Eyebrow>
				<Button asChild size="xs" variant="outline" className="shrink-0">
					<Link to={modelPaths.model(graph, model)}>Review</Link>
				</Button>
			</div>
			{check.isPending ? (
				<Spinner className="mx-auto" />
			) : (
				<ul className="flex flex-col gap-1.5 text-sm">
					{check.data?.staged.map((c) => (
						<li
							key={`${c.kind}:${c.target}:${c.where}`}
							className="flex items-center gap-2"
						>
							<Badge tone={KIND_TONE[c.kind]} variant="soft" size="xs">
								{c.kind}
							</Badge>
							<span className="truncate font-mono">{c.where}</span>
						</li>
					))}
				</ul>
			)}
		</section>
	);
}

/** The rail panel's body (`<ModellerApp changes={{ component }}>`). */
export function ChangesPanel() {
	const { graph = "" } = useParams();
	const drafts = (useGlobalModel(graph).data?.models ?? []).filter(
		(m) => m.draft !== null,
	);
	return (
		<div className="flex flex-col gap-4 overflow-auto p-3">
			{drafts.length === 0 ? (
				<p className="text-muted-foreground text-sm">Nothing is staged.</p>
			) : (
				drafts.map((m) => (
					<Draft
						key={m.name}
						graph={graph}
						model={m.name}
						version={m.draft as number}
					/>
				))
			)}
		</div>
	);
}
