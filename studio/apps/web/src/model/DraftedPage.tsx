/**
 * Drafted from the data, as the canvas board of that name draws it: what drafting a model from the data read (labels,
 * relationship types, nodes, the sample), the node and edge types it made, and each choice with why, those a person
 * should decide marked *needs a look*. New model › From the data opens here.
 *
 * Every number is the engine's drafted record (`GET …/models/{model}/drafted`), kept on the model's v1: the page shows
 * what was drafted, not the draft as edited since. While the draft is open it offers **Discard draft** (a model never
 * published is deleted, as nothing of it was live), **Open the draft** and **Review and publish v1**.
 */

import { dataVar } from "@invana/styling/color";
import {
	Badge,
	Button,
	Card,
	CardContent,
	ConfirmDelete,
	Eyebrow,
	StatusDot,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { useState } from "react";
import { useNavigate, useParams } from "react-router";
import { count, PageTitle } from "@/app/PageTitle";
import { ProblemAlert } from "@/app/ProblemAlert";
import { usePageStatus } from "@/app/StatusBar";
import { ErrorAlert, Loading, NotFound } from "@/app/states";
import { isNotFound } from "./isNotFound";
import { PublishDialog } from "./PublishDialog";
import { modelPaths } from "./paths";
import {
	type Drafted,
	type ModelInfo,
	type StitchInput,
	type StitchSuggestion,
	useDeleteTarget,
	useDraft,
	useDrafted,
	useGraph,
	useModel,
	useModelStitchSuggestions,
	useStitch,
} from "./queries";

export function DraftedPage() {
	const { graph = "", model: name = "" } = useParams();
	const model = useModel(graph, name);
	const drafted = useDrafted(graph, name);
	const m = model.data;
	usePageStatus(
		m ? `${m.name} · drafted from the data` : null,
		m?.draft ? `v${m.draft} draft · ${m.staged} staged` : undefined,
		"warning",
	);

	const failed = model.error ?? drafted.error;
	if (!failed && (model.isPending || drafted.isPending)) return <Loading />;
	if (failed || !model.data || !drafted.data)
		return !failed || isNotFound(failed) ? (
			<NotFound
				thing={model.isError ? "Model" : "Drafted record"}
				backTo={modelPaths.global(graph)}
				backLabel="Global model"
			/>
		) : (
			<div className="p-6">
				<ErrorAlert
					error={failed}
					onRetry={() => {
						void model.refetch();
						void drafted.refetch();
					}}
				/>
			</div>
		);
	return <Page graph={graph} model={model.data} drafted={drafted.data} />;
}

function Page({
	graph,
	model,
	drafted,
}: {
	graph: string;
	model: ModelInfo;
	drafted: Drafted;
}) {
	const database = useGraph(graph).data?.connection_name ?? graph;
	return (
		<div className="flex flex-col">
			<div className="p-6">
				<PageTitle
					title={
						<span className="flex items-center gap-2.5">
							<span
								aria-hidden
								className="size-3 shrink-0 rounded-full"
								style={{ background: dataVar(model.hue) }}
							/>
							{model.name}
						</span>
					}
					badges={
						model.active ? (
							<Badge tone="success" variant="soft" size="sm">
								v{model.active} active
							</Badge>
						) : (
							<Badge tone="warning" variant="soft" size="sm">
								v{model.draft} draft · never published
							</Badge>
						)
					}
					lead={
						<>
							Drafted from {count(drafted.labels, "label")} and{" "}
							{count(drafted.relationship_types, "relationship type")} in{" "}
							{database}. Read {drafted.nodes_read.toLocaleString()} nodes;
							sampled up to {drafted.sample_per_label.toLocaleString()} a label.
							{model.draft &&
								" Review each choice below; change any of them in the draft."}
						</>
					}
					actions={<Actions graph={graph} model={model} />}
				/>
			</div>

			<div className="flex border-t">
				<aside className="flex w-75 shrink-0 flex-col gap-6 border-r p-4">
					<section className="flex flex-col gap-2">
						<Eyebrow>Node types · {drafted.node_types.length}</Eyebrow>
						<ul className="flex flex-col gap-2 text-sm">
							{drafted.node_types.map((t) => (
								<li key={t.name} className="flex items-center gap-2">
									<span
										aria-hidden
										className="size-2.5 shrink-0 rounded-full"
										style={{ background: dataVar(model.hue) }}
									/>
									<span className="font-semibold">{t.name}</span>
									<span className="ml-auto text-muted-foreground text-xs">
										{count(t.properties, "property", "properties")} ·{" "}
										{t.key ? `key ${t.key}` : "no key"}
									</span>
								</li>
							))}
						</ul>
					</section>
					<section className="flex flex-col gap-2">
						<Eyebrow>Edge types · {drafted.edge_types.length}</Eyebrow>
						<ul className="flex flex-col gap-2 text-sm">
							{drafted.edge_types.map((e) => (
								<li key={e.name}>
									<span className="font-semibold">{e.name}</span>{" "}
									<span className="text-muted-foreground text-xs">
										{e.source} → {e.target}
									</span>
								</li>
							))}
						</ul>
					</section>
					<Suggested graph={graph} model={model} />
				</aside>

				<section className="flex min-w-0 flex-1 flex-col gap-3 p-4">
					<div className="flex items-baseline gap-3">
						<h2 className="font-semibold text-sm">Each choice and why</h2>
						<span className="text-muted-foreground text-xs">
							{count(drafted.choices_count, "choice")}
							{drafted.look_count > 0 && (
								<span className="text-warning">
									{" "}
									· {drafted.look_count} need
									{drafted.look_count === 1 ? "s" : ""} a look
								</span>
							)}
						</span>
					</div>
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>In the data</TableHead>
								<TableHead>Became</TableHead>
								<TableHead>Why</TableHead>
								<TableHead>State</TableHead>
							</TableRow>
						</TableHeader>
						<TableBody>
							{drafted.choices.map((c) => (
								<TableRow key={`${c.source}:${c.became}`}>
									<TableCell className="font-mono">{c.source}</TableCell>
									<TableCell className="font-semibold">{c.became}</TableCell>
									<TableCell className="text-muted-foreground">
										{c.why}
									</TableCell>
									<TableCell>
										<span
											className={`flex items-center gap-1.5 text-xs ${c.look ? "text-warning" : "text-success"}`}
										>
											<StatusDot
												tone={c.look ? "warning" : "success"}
												size="xs"
											/>
											{c.look ? "needs a look" : "kept"}
										</span>
									</TableCell>
								</TableRow>
							))}
						</TableBody>
					</Table>
				</section>
			</div>
		</div>
	);
}

/** Stitches the data suggests for this model; the engine refuses one to a model never published, so Accept waits for v1. */
function Suggested({ graph, model }: { graph: string; model: ModelInfo }) {
	const suggestions = useModelStitchSuggestions(graph, model.name, true);
	const stitch = useStitch(graph);
	const [dismissed, setDismissed] = useState<string[]>([]);
	const id = (g: StitchSuggestion) =>
		`${g.from_model}.${g.from_type}.${g.from_property}>${g.to_model}.${g.to_type}.${g.to_property}`;
	// The model's own types read bare; the other side names its model.
	const side = (m: string, t: string, p: string) =>
		m === model.name ? `${t}.${p}` : `${m}.${t}.${p}`;
	const shown = (suggestions.data ?? []).filter(
		(g) => !dismissed.includes(id(g)),
	);
	if (shown.length === 0) return null;
	return (
		<section className="flex flex-col gap-2">
			<Eyebrow>Stitch suggested · {shown.length}</Eyebrow>
			{shown.map((g) => (
				<Card key={id(g)}>
					<CardContent className="flex flex-col gap-2 text-sm">
						<span>
							{side(g.from_model, g.from_type, g.from_property)} ≡{" "}
							{side(g.to_model, g.to_type, g.to_property)}
						</span>
						<span className="text-muted-foreground text-xs">
							{g.matched.toLocaleString()} of {g.from_sampled.toLocaleString()}{" "}
							values match. Declared only if you accept it.
						</span>
						<div className="flex items-center gap-2">
							<Button
								size="sm"
								variant="outline"
								disabled={!model.active || stitch.isPending}
								onClick={() =>
									stitch.mutate({
										op: "declare",
										body: {
											kind: "anchor",
											match: "exact",
											crossable: true,
											from_model: g.from_model,
											from_type: g.from_type,
											from_property: g.from_property,
											to_model: g.to_model,
											to_type: g.to_type,
											to_property: g.to_property,
										} as StitchInput,
									})
								}
							>
								Accept
							</Button>
							<Button
								size="sm"
								variant="ghost"
								onClick={() => setDismissed([...dismissed, id(g)])}
							>
								Dismiss
							</Button>
						</div>
						{!model.active && (
							<span className="text-muted-foreground text-xs">
								Accept after v{model.draft} is published.
							</span>
						)}
					</CardContent>
				</Card>
			))}
		</section>
	);
}

/** Discard draft · Open the draft · Review and publish v1 while the draft is open; else Open the model. */
function Actions({ graph, model }: { graph: string; model: ModelInfo }) {
	const navigate = useNavigate();
	const draft = useDraft(graph, model.name);
	const remove = useDeleteTarget(graph, { kind: "model", name: model.name });
	const [publishing, setPublishing] = useState(false);
	const [discarding, setDiscarding] = useState(false);
	const open = () => navigate(modelPaths.model(graph, model.name, "types"));
	if (!model.draft)
		return (
			<Button size="sm" variant="outline" onClick={open}>
				Open the model
			</Button>
		);
	// A model never published holds nothing but this draft: discarding it deletes the model.
	const discard = () =>
		model.active
			? draft.mutate(
					{ op: "discard" },
					{ onSuccess: () => navigate(modelPaths.model(graph, model.name)) },
				)
			: remove.mutate(undefined, {
					onSuccess: () => navigate(modelPaths.global(graph)),
				});
	return (
		<>
			<Button size="sm" variant="ghost" onClick={() => setDiscarding(true)}>
				Discard draft
			</Button>
			<Button size="sm" variant="outline" onClick={open}>
				Open the draft
			</Button>
			<Button size="sm" onClick={() => setPublishing(true)}>
				Review and publish v{model.draft}
			</Button>
			<ConfirmDelete
				open={discarding}
				onOpenChange={setDiscarding}
				light
				label="Discard"
				title={`Discard the draft of ${model.name}?`}
				description={
					model.active
						? `v${model.active} stays active.`
						: `${model.name} was never published, so discarding its draft deletes the model.`
				}
				pending={draft.isPending || remove.isPending}
				error={
					(draft.error ?? remove.error) ? (
						<ProblemAlert error={draft.error ?? remove.error} />
					) : undefined
				}
				onConfirm={discard}
			/>
			<PublishDialog
				graph={graph}
				model={model}
				open={publishing}
				onOpenChange={setPublishing}
			/>
		</>
	);
}
