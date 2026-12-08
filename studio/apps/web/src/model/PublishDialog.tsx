/**
 * Publish a draft: what it changes against the active version (an edit made
 * and undone shows no change), each edit and who made it, why it cannot be
 * published yet if it cannot, and what the data holds against its rules (a broken
 * rule only warns). Indexes and constraints are not shown: Invana does not
 * change a database's schema.
 */

import { type FieldValues, Form, FormField, useForm } from "@invana/forms";
import {
	Button,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	Eyebrow,
	Spinner,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { useNavigate } from "react-router";
import { ProblemAlert } from "@/app/ProblemAlert";
import { when } from "./Health";
import { describeChange, Who } from "./history";
import { modelPaths } from "./paths";
import {
	type ModelInfo,
	useDraft,
	useDraftCheck,
	useVersionChanges,
} from "./queries";
import { useSchemaSlots } from "./SchemaSlots";

export function PublishDialog({
	graph,
	model,
	open,
	onOpenChange,
}: {
	graph: string;
	model: ModelInfo;
	open: boolean;
	onOpenChange: (open: boolean) => void;
}) {
	const navigate = useNavigate();
	const PublishChanges = useSchemaSlots().publishChanges;
	const check = useDraftCheck(graph, model.name, open);
	const draft = useDraft(graph, model.name);
	const edits = useVersionChanges(graph, model.name, model.draft, open);
	const form = useForm<FieldValues>({
		defaultValues: { publish: { note: "" } },
	});
	const { note } = form.watch("publish") as { note: string };
	const prechecks = check.data?.prechecks ?? [];
	const refusals = prechecks.filter((c) => c.refuses);
	const warnings = prechecks.filter((c) => !c.refuses);
	// A draft that stages nothing against the active version is refused (version.nothing_staged).
	const empty = model.active != null && check.data?.staged.length === 0;
	const blocked =
		(check.data?.issues.length ?? 0) > 0 || refusals.length > 0 || empty;
	// The note is required: why this version, kept on it and in History.
	const unnoted = note.trim() === "";

	const publish = () =>
		draft.mutate(
			{ op: "publish", note },
			{ onSuccess: () => onOpenChange(false) },
		);

	return (
		<Dialog open={open} onOpenChange={onOpenChange}>
			<DialogContent className="sm:max-w-2xl">
				<Form {...form}>
					<DialogHeader>
						<DialogTitle>
							Publish {model.name} v{model.draft}
						</DialogTitle>
						<DialogDescription>
							{model.active
								? `v${model.draft} becomes active and v${model.active} is retired. Queries read v${model.draft} from then on.`
								: `v${model.draft} becomes the first active version.`}
						</DialogDescription>
					</DialogHeader>

					{check.isPending ? (
						<Spinner className="mx-auto" />
					) : check.isError ? (
						<ProblemAlert error={check.error} />
					) : (
						<div className="flex max-h-[60vh] flex-col gap-5 overflow-auto">
							<section className="flex flex-col gap-2">
								<Eyebrow>
									What it changes · {check.data.staged.length} · against{" "}
									{model.active ? `v${model.active}` : "nothing published"}
								</Eyebrow>
								<div className="rounded-control border">
									<Table>
										<TableHeader>
											<TableRow>
												<TableHead>Change</TableHead>
												<TableHead>Where</TableHead>
												<TableHead>Was</TableHead>
												<TableHead>Becomes</TableHead>
											</TableRow>
										</TableHeader>
										<TableBody>
											{check.data.staged.map((c) => (
												<TableRow key={`${c.kind}:${c.target}:${c.where}`}>
													<TableCell className="text-muted-foreground">
														{c.kind}
													</TableCell>
													<TableCell className="font-mono">{c.where}</TableCell>
													<TableCell className="text-muted-foreground">
														{c.before ?? "—"}
													</TableCell>
													<TableCell>{c.after ?? "—"}</TableCell>
												</TableRow>
											))}
										</TableBody>
									</Table>
								</div>
							</section>
							<section className="flex flex-col gap-2">
								<Eyebrow>
									Edits · {edits.data?.length ?? 0} · each with who made it
								</Eyebrow>
								<div className="rounded-control border">
									<Table>
										<TableHeader>
											<TableRow>
												<TableHead>When</TableHead>
												<TableHead>Change</TableHead>
												<TableHead>Who</TableHead>
											</TableRow>
										</TableHeader>
										<TableBody>
											{(edits.data ?? []).map((c) => {
												const words = describeChange(c);
												return (
													<TableRow key={c.id}>
														<TableCell className="text-muted-foreground text-sm">
															{when(c.created_at)}
														</TableCell>
														<TableCell>
															<span className="font-semibold">
																{words.what}
															</span>
															{c.op === "change" && (
																<span className="text-muted-foreground">
																	{" "}
																	· {words.was} → {words.became}
																</span>
															)}
														</TableCell>
														<TableCell>
															<Who
																name={c.actor}
																apiKey={c.actor_kind === "api_key"}
																assistant={c.proposal_id != null}
															/>
														</TableCell>
													</TableRow>
												);
											})}
										</TableBody>
									</Table>
								</div>
							</section>

							{blocked && (
								<section className="flex flex-col gap-2">
									<Eyebrow>
										Fix before publishing ·{" "}
										{check.data.issues.length + refusals.length}
									</Eyebrow>
									<ul className="flex flex-col gap-1 text-destructive text-sm">
										{check.data.issues.map((i) => {
											// `where` is the type, or `type.property`: its page is where it is fixed.
											const owner = i.where.split(".")[0];
											const found = model.draft_version?.node_types.find(
												(t) => t.name === owner,
											);
											return (
												<li key={`${i.code}:${i.where}`}>
													{i.message}
													{found && (
														<Button
															variant="link"
															size="sm"
															onClick={() => {
																onOpenChange(false);
																navigate(
																	modelPaths.type(graph, model.name, found.key),
																);
															}}
														>
															Go to {found.name}
														</Button>
													)}
												</li>
											);
										})}
										{refusals.map((c) => (
											<li key={`${c.rule}:${c.where}`}>{c.message}</li>
										))}
									</ul>
								</section>
							)}

							{warnings.length > 0 && (
								<section className="flex flex-col gap-2">
									<Eyebrow>The data · {warnings.length}</Eyebrow>
									<ul className="flex flex-col gap-1 text-sm text-warning">
										{warnings.map((c) => (
											<li key={`${c.rule}:${c.where}`}>{c.message}</li>
										))}
									</ul>
									<p className="text-muted-foreground text-sm">
										The database does not enforce these; publishing goes ahead.
									</p>
								</section>
							)}

							{PublishChanges && (
								<PublishChanges
									graph={graph}
									model={model.name}
									plan={check.data.indexes}
								/>
							)}

							<FormField.ObjectField
								control={form.control}
								name="publish"
								fields={[
									{
										name: "note",
										type: "textarea",
										label: "Why this version · required",
										colSpan: 2,
									},
								]}
								labelPosition="top"
								columns={2}
							/>
						</div>
					)}

					{draft.isError && (
						<ProblemAlert
							error={draft.error}
							fixes={{
								retry: publish,
								"discard-draft": () =>
									draft.mutate(
										{ op: "discard" },
										{ onSuccess: () => onOpenChange(false) },
									),
							}}
						/>
					)}
					<DialogFooter>
						<Button variant="outline" onClick={() => onOpenChange(false)}>
							Cancel
						</Button>
						{empty && (
							<span className="text-muted-foreground mr-auto self-center text-sm">
								Nothing is staged against v{model.active}: change something, or
								discard the draft.
							</span>
						)}
						{unnoted && !blocked && (
							<span className="text-muted-foreground mr-auto self-center text-sm">
								Write why this version, to publish: it goes into History.
							</span>
						)}
						<Button
							onClick={publish}
							disabled={
								check.isPending || blocked || unnoted || draft.isPending
							}
						>
							Publish v{model.draft}
						</Button>
					</DialogFooter>
				</Form>
			</DialogContent>
		</Dialog>
	);
}
