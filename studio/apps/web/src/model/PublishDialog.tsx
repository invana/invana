/**
 * Publish a draft, as the canvas board *Publish AirRoutes v2* draws it: what it changes against the active version
 * (an edit made and undone shows no change), every check the engine ran with its outcome
 * (a refusing one lists what to fix), what reads the model, the required note and whether the draft is breaking.
 * Every number and verdict is the engine's. Indexes and constraints are not shown: Invana does not change a
 * database's schema, so an enterprise app draws them in the `publishChanges` slot.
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
	StatusDot,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { useNavigate } from "react-router";
import { ProblemAlert } from "@/app/ProblemAlert";
import { modelPaths } from "./paths";
import {
	type DraftCheck,
	type ModelInfo,
	useDraft,
	useDraftCheck,
	useModelCounts,
} from "./queries";
import { useSchemaSlots } from "./SchemaSlots";

/** A staged change's kind, as the board colours it. */
const KIND_TONE = {
	added: "success",
	changed: "warning",
	removed: "destructive",
} as const;

/** A check's outcome, as the board colours it. */
const OUTCOME_TONE = {
	passed: "success",
	warns: "warning",
	refused: "error",
} as const;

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
	const PublishChanges = useSchemaSlots().publishChanges;
	const check = useDraftCheck(graph, model.name, open);
	const counts = useModelCounts(graph, model.name);
	const draft = useDraft(graph, model.name);
	const form = useForm<FieldValues>({
		defaultValues: { publish: { note: "" } },
	});
	const { note } = form.watch("publish") as { note: string };
	const refusals = (check.data?.prechecks ?? []).filter((c) => c.refuses);
	// A draft that stages nothing against the active version is refused (version.nothing_staged).
	const empty = model.active != null && check.data?.staged.length === 0;
	const blocked =
		(check.data?.issues.length ?? 0) > 0 || refusals.length > 0 || empty;
	// The note is required: why this version, kept on it and in History.
	const unnoted = note.trim() === "";
	const stitches = check.data?.checks.find((c) => c.code === "stitches.ends");

	// Why Publish is off, as its tooltip: it never replaces the breaking line in the footer.
	const reason = empty
		? `Nothing is staged against v${model.active}: change something, or discard the draft.`
		: unnoted && !blocked
			? "Write a note for the history, to publish."
			: undefined;

	const publish = () =>
		draft.mutate(
			{ op: "publish", note },
			{ onSuccess: () => onOpenChange(false) },
		);

	return (
		<Dialog open={open} onOpenChange={onOpenChange}>
			<DialogContent className="sm:max-w-[760px]">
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
						<div className="flex max-h-[68vh] flex-col gap-5 overflow-auto">
							<Staged check={check.data} model={model} />
							<Checks
								graph={graph}
								check={check.data}
								model={model}
								onClose={() => onOpenChange(false)}
							/>

							{PublishChanges && (
								<PublishChanges
									graph={graph}
									model={model.name}
									plan={check.data.indexes}
								/>
							)}

							{counts.data && (
								<section className="flex flex-col gap-2">
									<Eyebrow>What reads this model</Eyebrow>
									<ul className="flex flex-col gap-1 text-sm">
										<li>
											{counts.data.worlds.seeing} world
											{counts.data.worlds.seeing === 1 ? " sees" : "s see"}{" "}
											{model.name}
										</li>
										<li>
											{counts.data.stitches} stitch
											{counts.data.stitches === 1 ? " ends" : "es end"} here
											{counts.data.stitches > 0 && stitches && (
												<span className="text-muted-foreground">
													,{" "}
													{stitches.outcome === "passed"
														? "all kept"
														: `${stitches.detail} kept`}
												</span>
											)}
										</li>
									</ul>
								</section>
							)}

							<FormField.ObjectField
								control={form.control}
								name="publish"
								fields={[
									{
										name: "note",
										type: "textarea",
										label: "Note for the history",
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
					<DialogFooter className="sm:items-center sm:justify-between">
						<span
							className={
								check.data?.breaking?.breaking
									? "text-sm text-warning"
									: "text-muted-foreground text-sm"
							}
						>
							{check.data?.breaking?.why}
						</span>
						<span className="flex items-center gap-2">
							<Button variant="outline" onClick={() => onOpenChange(false)}>
								Cancel
							</Button>
							<Button
								onClick={publish}
								disabled={
									check.isPending || blocked || unnoted || draft.isPending
								}
								title={reason}
							>
								Publish v{model.draft}
							</Button>
						</span>
					</DialogFooter>
				</Form>
			</DialogContent>
		</Dialog>
	);
}

/** What the draft changes against the active version, its version numbers as column heads. */
function Staged({ check, model }: { check: DraftCheck; model: ModelInfo }) {
	return (
		<section className="flex flex-col gap-2">
			<Eyebrow>What changes · {check.staged.length}</Eyebrow>
			<Table>
				<TableHeader>
					<TableRow>
						<TableHead>Change</TableHead>
						<TableHead>Where</TableHead>
						<TableHead>
							{model.active ? `v${model.active}` : "Before"}
						</TableHead>
						<TableHead>v{model.draft}</TableHead>
					</TableRow>
				</TableHeader>
				<TableBody>
					{check.staged.map((c) => (
						<TableRow key={`${c.kind}:${c.target}:${c.where}`}>
							<TableCell>
								<Badge tone={KIND_TONE[c.kind]} variant="soft" size="xs">
									{c.kind}
								</Badge>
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
		</section>
	);
}

/** Every check the engine ran, with its outcome; one that refuses or warns lists what it found under it. */
function Checks({
	graph,
	check,
	model,
	onClose,
}: {
	graph: string;
	check: DraftCheck;
	model: ModelInfo;
	onClose: () => void;
}) {
	const navigate = useNavigate();
	return (
		<section className="flex flex-col gap-2">
			<Eyebrow>Checks</Eyebrow>
			<ul className="flex flex-col text-sm">
				{check.checks.map((c) => {
					const issues = check.issues.filter((i) => i.check === c.code);
					const found = check.prechecks.filter((p) => p.check === c.code);
					return (
						<li key={c.code} className="flex flex-col gap-1 py-1">
							<span className="flex items-center gap-2">
								<StatusDot tone={OUTCOME_TONE[c.outcome]} size="xs" />
								{c.label}
								<span className="ml-auto text-muted-foreground">
									{c.detail ?? c.outcome}
								</span>
							</span>
							{(issues.length > 0 || found.length > 0) && (
								<ul className="flex flex-col gap-1 pl-4">
									{issues.map((i) => {
										// `where` is the type, or `type.property`: its page is where it is fixed.
										const owner = i.where.split(".")[0];
										const type = model.draft_version?.node_types.find(
											(t) => t.name === owner,
										);
										return (
											<li
												key={`${i.code}:${i.where}`}
												className="text-destructive"
											>
												{i.message}
												{type && (
													<Button
														variant="link"
														size="sm"
														onClick={() => {
															onClose();
															navigate(
																modelPaths.type(graph, model.name, type.key),
															);
														}}
													>
														Go to {type.name}
													</Button>
												)}
											</li>
										);
									})}
									{found.map((p) => (
										<li
											key={`${p.rule}:${p.where}`}
											className={
												p.refuses ? "text-destructive" : "text-warning"
											}
										>
											{p.message}
										</li>
									))}
								</ul>
							)}
						</li>
					);
				})}
			</ul>
		</section>
	);
}
