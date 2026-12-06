/**
 * Publish a draft: what it changes against the active version (an edit made
 * and undone shows no change), each edit and who made it, why it cannot be
 * published yet if it cannot, what the data holds against its rules (a repeat
 * under a new unique constraint refuses; the rest only warn), and the indexes
 * and constraints publishing creates in the database. The version goes active only when every database
 * change succeeds.
 */
import { type FieldValues, Form, FormField, useForm } from "@invana/forms";
import {
	Badge,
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
import { problemMessage } from "@invana-studio/api-client";
import { when } from "./Health";
import { describeChange, Who } from "./history";
import {
	type ModelInfo,
	useDraft,
	useDraftCheck,
	useVersionChanges,
} from "./queries";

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
	const check = useDraftCheck(graph, model.name, open);
	const draft = useDraft(graph, model.name);
	const edits = useVersionChanges(graph, model.name, model.draft, open);
	const form = useForm<FieldValues>({
		defaultValues: { publish: { drop: false, note: "" } },
	});
	const { drop, note } = form.watch("publish") as {
		drop: boolean;
		note: string;
	};
	const plan = check.data?.indexes;
	const changes =
		(plan?.create.length ?? 0) + (drop ? (plan?.drop.length ?? 0) : 0);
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
			{ op: "publish", note, drop_undeclared: drop },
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
						<p role="alert" className="text-destructive text-sm">
							{problemMessage(check.error)}
						</p>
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
										{check.data.issues.map((i) => (
											<li key={`${i.code}:${i.where}`}>{i.message}</li>
										))}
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

							<section className="flex flex-col gap-2">
								<Eyebrow>
									Database changes · {plan?.supported ? changes : "none"}
								</Eyebrow>
								{plan?.supported ? (
									<>
										<ul className="flex flex-col gap-1 text-sm">
											{plan.create.map((i) => (
												<li key={`c:${i.label}:${i.keys.join()}:${i.kind}`}>
													<Badge tone="success">create</Badge> {i.kind} on{" "}
													<span className="font-mono">
														{i.label}({i.keys.join(", ")})
													</span>
												</li>
											))}
											{plan.create.length === 0 && (
												<li className="text-muted-foreground">
													Every declared index already exists.
												</li>
											)}
										</ul>
										{plan.drop.length > 0 && (
											<FormField.ObjectField
												control={form.control}
												name="publish"
												fields={[
													{
														name: "drop",
														type: "boolean",
														control: "checkbox",
														label: `Also drop ${plan.drop.length} index${plan.drop.length === 1 ? "" : "es"} this version no longer declares`,
														colSpan: 2,
													},
												]}
												labelPosition="top"
												columns={2}
											/>
										)}
										<p className="text-muted-foreground text-sm">
											v{model.draft} goes active only after every change
											succeeds; if one fails, it stays a draft and what was
											created is listed.
										</p>
									</>
								) : (
									<p className="text-muted-foreground text-sm">
										This database does not manage indexes through Invana; they
										stay declared.
									</p>
								)}
							</section>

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
						<p role="alert" className="text-destructive text-sm">
							{problemMessage(draft.error)}
						</p>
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
							{changes > 0
								? ` and apply ${changes} change${changes === 1 ? "" : "s"}`
								: ""}
						</Button>
					</DialogFooter>
				</Form>
			</DialogContent>
		</Dialog>
	);
}
