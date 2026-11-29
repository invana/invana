/**
 * The Graph's guardrails: what may never leave it, or leaves it masked. Each is
 * in force in every World. The table shows each one's target, rule, how many
 * properties it matches in the active versions (one that matches nothing after
 * a rename is flagged) and when it changed. The owner adds and edits one in a
 * modal, which shows what the target matches as it is typed, and why (a tag,
 * a deprecated status), offers the tags in use, and refuses a target that
 * matches nothing; it is deleted from its row.
 */
import {
	type FieldConfig,
	FieldGroup,
	type FieldValues,
	Form,
	FormField,
	useForm,
} from "@invana/forms";
import {
	Badge,
	Button,
	ConfirmDelete,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuSeparator,
	DropdownMenuTrigger,
	EmptyState,
	StatusDot,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { MoreHorizontal, Pencil, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { useParams } from "react-router";
import { count, PageTitle } from "@/app/PageTitle";
import { ErrorAlert, Loading } from "@/app/states";
import {
	type GuardrailInfo,
	type GuardrailInput,
	useGuardrailEdit,
	useGuardrailMatches,
	useGuardrails,
	useTags,
} from "./queries";

const RULES: Record<GuardrailInput["rule"], { label: string; says: string }> = {
	never_leaves: {
		label: "Never leaves",
		says: "Never returned, and a query may not filter on it.",
	},
	masked: {
		label: "Masked",
		says: "Returned as •••; a query may still filter on it.",
	},
};

export function GuardrailDialog({
	graph,
	rail,
	onClose,
}: {
	graph: string;
	/** The guardrail to edit; left out, the modal adds one. */
	rail?: GuardrailInfo;
	onClose: () => void;
}) {
	const edit = useGuardrailEdit(graph);
	const form = useForm<FieldValues>({
		defaultValues: {
			rail: {
				name: rail?.name ?? "",
				rule: rail?.rule ?? "never_leaves",
				target: rail?.target ?? "",
			},
		},
	});
	const { name, rule, target } = form.watch("rail") as {
		name: string;
		rule: GuardrailInput["rule"];
		target: string;
	};
	const fields: FieldConfig[] = [
		{
			name: "name",
			type: "text",
			label: "Name",
			placeholder: "personal data",
			autoFocus: true,
			colSpan: 2,
		},
		{
			name: "rule",
			type: "radio",
			label: "Rule",
			colSpan: 2,
			options: Object.entries(RULES).map(([value, { label, says }]) => ({
				label,
				value,
				description: says,
			})),
		},
		{
			name: "target",
			type: "text",
			label: "Target",
			placeholder: "Fleet.Operator.email",
			description:
				"Model.Type.property, *.property on every type, Model.Type for all of a type, or tag:pii for every property carrying the tag.",
			colSpan: 2,
		},
	];
	const tags = useTags(graph);
	const matches = useGuardrailMatches(graph, target);
	const found = matches.data;
	const settled = found?.target === target.trim();

	const submit = form.handleSubmit(() => {
		const body = { name: name.trim(), rule, target: target.trim() };
		edit.mutate(
			rail ? { op: "change", id: rail.id, body } : { op: "create", body },
			{ onSuccess: onClose },
		);
	});

	return (
		<Dialog open onOpenChange={(open) => !open && onClose()}>
			<DialogContent className="sm:max-w-lg">
				<Form {...form}>
					<form onSubmit={submit}>
						<FieldGroup>
							<DialogHeader>
								<DialogTitle>
									{rail ? `Edit ${rail.name}` : `New guardrail in ${graph}`}
								</DialogTitle>
								<DialogDescription>
									In force at once, in every World of {graph}.
								</DialogDescription>
							</DialogHeader>
							<FormField.ObjectField
								control={form.control}
								name="rail"
								fields={fields}
								labelPosition="top"
								columns={2}
							/>
							{tags.data && tags.data.length > 0 && (
								<div className="flex flex-wrap items-center gap-1.5 text-muted-foreground text-sm">
									<span>Tags in use:</span>
									{tags.data.map((t) => (
										<Button
											key={t.tag}
											type="button"
											variant="outline"
											size="xs"
											onClick={() =>
												form.setValue("rail.target", `tag:${t.tag}`)
											}
										>
											{t.tag}
											<span className="text-muted-foreground">
												{t.properties}
											</span>
										</Button>
									))}
								</div>
							)}
							{found && settled && (
								<div
									role="status"
									aria-label="What it matches"
									className="flex flex-col gap-1 rounded-control border p-3 text-sm"
								>
									<span className="flex items-center gap-2 font-semibold">
										<StatusDot tone={found.problem ? "error" : "success"} />
										{found.problem
											? "Matches nothing"
											: `Matches ${found.matches.length} ${found.matches.length === 1 ? "property" : "properties"}`}
									</span>
									{found.problem ? (
										<span className="text-muted-foreground">
											{found.problem}
										</span>
									) : (
										<ul className="flex flex-col gap-0.5">
											{found.matches.map((m) => (
												<li key={m.property} className="flex gap-2">
													<span className="font-mono">{m.property}</span>
													{m.reason && (
														<span className="text-muted-foreground">
															{m.reason}
														</span>
													)}
												</li>
											))}
										</ul>
									)}
								</div>
							)}
							{edit.error && (
								<p role="alert" className="text-destructive text-sm">
									{problemMessage(edit.error)}
								</p>
							)}
							<DialogFooter>
								<Button type="button" variant="outline" onClick={onClose}>
									Cancel
								</Button>
								<Button
									type="submit"
									disabled={
										!name.trim() ||
										!settled ||
										!!found?.problem ||
										edit.isPending
									}
								>
									{rail ? "Save" : "Add guardrail"}
								</Button>
							</DialogFooter>
						</FieldGroup>
					</form>
				</Form>
			</DialogContent>
		</Dialog>
	);
}

export function GuardrailsPage() {
	const { graph = "" } = useParams();
	const rails = useGuardrails(graph);
	const edit = useGuardrailEdit(graph);
	const [open, setOpen] = useState<GuardrailInfo | "new" | null>(null);
	const [deleting, setDeleting] = useState<GuardrailInfo | null>(null);

	return (
		<div className="flex h-full flex-col gap-4 overflow-auto p-6">
			<PageTitle
				title="Guardrails"
				lead={[
					rails.data ? count(rails.data.length, "guardrail") : null,
					`What may never leave ${graph}, or leaves it masked. In force in every World, the default included; no World can lift one.`,
				]
					.filter(Boolean)
					.join(" · ")}
				actions={
					<Button size="sm" onClick={() => setOpen("new")}>
						<Plus /> New guardrail
					</Button>
				}
			/>
			{rails.isPending && <Loading />}
			{rails.isError && (
				<ErrorAlert error={rails.error} onRetry={() => void rails.refetch()} />
			)}
			{edit.isError && (
				<ErrorAlert error={edit.error} title="That didn't work" />
			)}
			{rails.data?.length === 0 && (
				<EmptyState
					title="No guardrails"
					description="Every property may leave the Graph in any World. Add one to keep a property in, or to show it masked."
					actions={
						<Button size="sm" onClick={() => setOpen("new")}>
							New guardrail
						</Button>
					}
				/>
			)}
			{rails.data && rails.data.length > 0 && (
				<Table>
					<TableHeader>
						<TableRow>
							<TableHead>Name</TableHead>
							<TableHead>Target</TableHead>
							<TableHead>Rule</TableHead>
							<TableHead>Matches</TableHead>
							<TableHead>Changed</TableHead>
							{<TableHead className="w-20" />}
						</TableRow>
					</TableHeader>
					<TableBody>
						{rails.data.map((r) => (
							<TableRow key={r.id}>
								<TableCell className="font-semibold">{r.name}</TableCell>
								<TableCell className="font-mono">{r.target}</TableCell>
								<TableCell>
									<Badge
										tone={r.rule === "never_leaves" ? "destructive" : "warning"}
									>
										{RULES[r.rule].label}
									</Badge>
								</TableCell>
								<TableCell>
									{r.matches === 0 ? (
										<Badge tone="warning">matches nothing</Badge>
									) : (
										`${r.matches} ${r.matches === 1 ? "property" : "properties"}`
									)}
								</TableCell>
								<TableCell className="text-muted-foreground">
									{new Date(r.updated_at).toLocaleDateString(undefined, {
										day: "numeric",
										month: "short",
									})}
								</TableCell>

								<TableCell className="text-right">
									<DropdownMenu>
										<DropdownMenuTrigger asChild>
											<Button
												variant="ghost"
												size="icon-xs"
												aria-label={`Actions for ${r.name}`}
											>
												<MoreHorizontal />
											</Button>
										</DropdownMenuTrigger>
										<DropdownMenuContent align="end">
											<DropdownMenuItem onSelect={() => setOpen(r)}>
												<Pencil /> Edit
											</DropdownMenuItem>
											<DropdownMenuSeparator />
											<DropdownMenuItem
												className="text-destructive focus:text-destructive"
												onSelect={() => setDeleting(r)}
											>
												<Trash2 /> Delete
											</DropdownMenuItem>
										</DropdownMenuContent>
									</DropdownMenu>
								</TableCell>
							</TableRow>
						))}
					</TableBody>
				</Table>
			)}
			{open && (
				<GuardrailDialog
					graph={graph}
					rail={open === "new" ? undefined : open}
					onClose={() => setOpen(null)}
				/>
			)}
			<ConfirmDelete
				open={deleting !== null}
				onOpenChange={(o) => {
					if (!o) {
						setDeleting(null);
						edit.reset();
					}
				}}
				title={`Delete guardrail ${deleting?.name ?? ""}?`}
				description={
					deleting
						? `${deleting.target} stops being ${deleting.rule === "never_leaves" ? "kept in the Graph" : "masked"} in every World.`
						: undefined
				}
				pending={edit.isPending}
				error={edit.error ? problemMessage(edit.error) : undefined}
				onConfirm={() => {
					if (deleting)
						edit.mutate(
							{ op: "delete", id: deleting.id },
							{ onSuccess: () => setDeleting(null) },
						);
				}}
			/>
		</div>
	);
}
