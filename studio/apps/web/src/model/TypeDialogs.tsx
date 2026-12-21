/** Add a node type or an edge type to a model's draft, and delete a node type from it. */

import {
	type FieldConfig,
	FieldGroup,
	type FieldValues,
	Form,
	FormField,
	type UseFormReturn,
	useForm,
} from "@invana/forms";
import {
	Button,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { useEffect } from "react";
import { ProblemAlert } from "@/app/ProblemAlert";
import { newNodeType } from "./newNodeType";
import {
	type DraftEdit,
	type ModelInfo,
	useDraft,
	useTypeDeleteImpact,
} from "./queries";

interface Props {
	graph: string;
	model: ModelInfo;
	open: boolean;
	onOpenChange: (open: boolean) => void;
}

function Shell({
	title,
	open,
	onOpenChange,
	form,
	fields,
	onSubmit,
	ready,
	pending,
	error,
	children,
}: {
	title: string;
	open: boolean;
	onOpenChange: (open: boolean) => void;
	form: UseFormReturn<FieldValues>;
	fields: FieldConfig[];
	onSubmit: () => void;
	ready: boolean;
	pending: boolean;
	error: unknown;
	children?: React.ReactNode;
}) {
	// Each opening starts from a blank form, so a cancelled one never leaks into the next.
	useEffect(() => {
		if (open) form.reset();
	}, [open, form]);
	return (
		<Dialog open={open} onOpenChange={onOpenChange}>
			<DialogContent>
				<Form {...form}>
					<form onSubmit={form.handleSubmit(onSubmit)}>
						<FieldGroup>
							<DialogHeader>
								<DialogTitle>{title}</DialogTitle>
								<DialogDescription>
									Added to the draft; nothing changes until it is published.
								</DialogDescription>
							</DialogHeader>
							<FormField.ObjectField
								control={form.control}
								name="type"
								fields={fields}
								labelPosition="top"
								columns={2}
							/>
							{children}
							{error ? <ProblemAlert error={error} /> : null}
							<DialogFooter>
								<Button
									type="button"
									variant="outline"
									onClick={() => onOpenChange(false)}
								>
									Cancel
								</Button>
								<Button type="submit" disabled={!ready || pending}>
									Add to draft
								</Button>
							</DialogFooter>
						</FieldGroup>
					</form>
				</Form>
			</DialogContent>
		</Dialog>
	);
}

/** Add to the draft, starting one first when the model has none: the first edit opens it. */
async function addToDraft(
	draft: ReturnType<typeof useDraft>,
	model: ModelInfo,
	edit: DraftEdit,
	done: () => void,
) {
	try {
		if (!model.draft) await draft.mutateAsync({ op: "start" });
		await draft.mutateAsync(edit);
		done();
	} catch {
		// the mutation holds the error; the dialog shows it
	}
}

export function NodeTypeDialog({ graph, model, open, onOpenChange }: Props) {
	const draft = useDraft(graph, model.name);
	const form = useForm<FieldValues>({
		defaultValues: { type: { name: "", label: "" } },
	});
	const { name, label } = form.watch("type") as {
		name: string;
		label: string;
	};
	const fields: FieldConfig[] = [
		{ name: "name", type: "text", label: "Name", autoFocus: true, colSpan: 2 },
		{
			name: "label",
			type: "text",
			label: "Label in DB",
			placeholder: name || "same as name",
			colSpan: 2,
		},
	];
	return (
		<Shell
			title={`New node type in ${model.name}`}
			open={open}
			onOpenChange={onOpenChange}
			form={form}
			fields={fields}
			ready={name.trim() !== ""}
			pending={draft.isPending}
			error={draft.error}
			onSubmit={() =>
				void addToDraft(
					draft,
					model,
					{
						op: "add-node",
						body: newNodeType(name.trim(), label.trim() || null),
					},
					() => onOpenChange(false),
				)
			}
		>
			<p className="text-muted-foreground text-xs">
				It starts with an <code>id</code> key; change it on the type's page.
			</p>
		</Shell>
	);
}

export function EdgeTypeDialog({ graph, model, open, onOpenChange }: Props) {
	const draft = useDraft(graph, model.name);
	const nodes = model.draft_version?.node_types ?? [];
	const form = useForm<FieldValues>({
		defaultValues: { type: { name: "", type: "", source: "", target: "" } },
	});
	const { name, type, source, target } = form.watch("type") as Record<
		"name" | "type" | "source" | "target",
		string
	>;
	const ends = nodes.map((n) => ({ label: n.name, value: n.name }));
	const fields: FieldConfig[] = [
		{ name: "name", type: "text", label: "Name", autoFocus: true },
		{
			name: "type",
			type: "text",
			label: "Type in DB",
			placeholder: name || "same as name",
		},
		{
			name: "source",
			type: "select",
			label: "From",
			placeholder: "Pick a node type",
			options: ends,
		},
		{
			name: "target",
			type: "select",
			label: "To",
			placeholder: "Pick a node type",
			options: ends,
		},
	];

	return (
		<Shell
			title={`New edge type in ${model.name}`}
			open={open}
			onOpenChange={onOpenChange}
			form={form}
			fields={fields}
			ready={name.trim() !== "" && source !== "" && target !== ""}
			pending={draft.isPending}
			error={draft.error}
			onSubmit={() =>
				void addToDraft(
					draft,
					model,
					{
						op: "add-edge",
						body: {
							name: name.trim(),
							type: type.trim() || null,
							source,
							target,
							description: "",
							status: "approved",
							tags: [],
							properties: [],
						},
					},
					() => onOpenChange(false),
				)
			}
		/>
	);
}

/** The wide confirmation for deleting a node type from the draft: what goes with it, what stays. */
export function DeleteTypeDialog({
	graph,
	model,
	type,
	inActive = true,
	open,
	onOpenChange,
	onDeleted,
}: Props & {
	/** The type, by its key and name. */
	type: { key: string; name: string } | null;
	/** The active version holds the type too, so it keeps it until the draft is published. */
	inActive?: boolean;
	onDeleted?: () => void;
}) {
	const draft = useDraft(graph, model.name);
	const impact = useTypeDeleteImpact(
		graph,
		model.name,
		type?.key ?? null,
		open,
	);
	const rows = impact.data
		? [
				...impact.data.edge_types.map((e) => ({
					name: `${e.name} · ${e.source} → ${e.target}`,
					kind: "edge type",
				})),
				...impact.data.constraints.map((c) => ({
					name: `${type?.name}.${c.property}`,
					kind: c.rule,
				})),
				...impact.data.worlds.map((w) => ({
					name: `World ${w.name}`,
					kind: w.how,
				})),
			]
		: [];
	const records = impact.data?.records;
	return (
		<Dialog
			open={open}
			onOpenChange={(o) => {
				onOpenChange(o);
				if (!o) draft.reset();
			}}
		>
			<DialogContent className="max-w-xl">
				<DialogHeader>
					<DialogTitle>Delete {type?.name} from the draft?</DialogTitle>
					<DialogDescription>
						It leaves the {model.name} v{model.draft} draft.
						{inActive && model.active !== null
							? ` v${model.active} keeps it until v${model.draft} is published.`
							: ""}
					</DialogDescription>
				</DialogHeader>
				{impact.isError ? (
					<ProblemAlert error={impact.error} />
				) : rows.length > 0 ? (
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>Goes with it</TableHead>
								<TableHead>Kind</TableHead>
							</TableRow>
						</TableHeader>
						<TableBody>
							{rows.map((r) => (
								<TableRow key={`${r.kind}:${r.name}`}>
									<TableCell>{r.name}</TableCell>
									<TableCell>{r.kind}</TableCell>
								</TableRow>
							))}
						</TableBody>
					</Table>
				) : null}
				{impact.data && (
					<p className="text-muted-foreground text-sm">
						{records == null
							? "Its records stay in the database; Database will show them as drift."
							: `Its ${records.toLocaleString()} ${records === 1 ? "record stays" : "records stay"} in the database; Database will show ${records === 1 ? "it" : "them"} as drift.`}{" "}
						Discard the draft to get it back.
					</p>
				)}
				{draft.isError && <ProblemAlert error={draft.error} />}
				<DialogFooter>
					<Button
						type="button"
						variant="outline"
						onClick={() => onOpenChange(false)}
					>
						Cancel
					</Button>
					<Button
						type="button"
						variant="destructive"
						disabled={!type || draft.isPending || impact.isPending}
						onClick={() =>
							type &&
							draft.mutate(
								{ op: "remove-node", key: type.key },
								{
									onSuccess: () => {
										onOpenChange(false);
										onDeleted?.();
									},
								},
							)
						}
					>
						Delete from draft
					</Button>
				</DialogFooter>
			</DialogContent>
		</Dialog>
	);
}

/** The modal for a node type's own fields (name, label in DB, description); the first save starts a draft when the model has none. */
export function EditTypeDialog({
	graph,
	model,
	type,
	open,
	onOpenChange,
	onSaved,
}: Props & {
	type: { key: string; name: string; label: string; description: string };
	/** Called after the save, with the type's new name. */
	onSaved?: (name: string) => void;
}) {
	const draft = useDraft(graph, model.name);
	const form = useForm<FieldValues>({
		defaultValues: { type: { name: "", label: "", description: "" } },
	});
	// biome-ignore lint/correctness/useExhaustiveDependencies: reset on each opening only
	useEffect(() => {
		if (!open) return;
		draft.reset();
		form.reset({
			type: {
				name: type.name,
				label: type.label,
				description: type.description,
			},
		});
	}, [open]);
	const value = form.watch("type") as {
		name: string;
		label: string;
		description: string;
	};
	const fields: FieldConfig[] = [
		{ name: "name", type: "text", label: "Name", autoFocus: true, colSpan: 2 },
		{ name: "label", type: "text", label: "Label in DB", colSpan: 2 },
		{ name: "description", type: "textarea", label: "Description", colSpan: 2 },
	];
	const save = async () => {
		try {
			if (!model.draft) await draft.mutateAsync({ op: "start" });
			await draft.mutateAsync({
				op: "change-node",
				key: type.key,
				body: {
					name: value.name.trim(),
					label: value.label.trim() || value.name.trim(),
					description: value.description,
				},
			});
			onOpenChange(false);
			onSaved?.(value.name.trim());
		} catch {
			// the mutation holds the error; the dialog shows it
		}
	};
	return (
		<Dialog open={open} onOpenChange={onOpenChange}>
			<DialogContent>
				<Form {...form}>
					<form onSubmit={form.handleSubmit(() => void save())}>
						<FieldGroup>
							<DialogHeader>
								<DialogTitle>Edit {type.name}</DialogTitle>
								<DialogDescription>
									{model.draft
										? `Saved to the ${model.name} v${model.draft} draft; nothing changes until it is published.`
										: `Saving starts a ${model.name} draft; nothing changes until it is published.`}
								</DialogDescription>
							</DialogHeader>
							<FormField.ObjectField
								control={form.control}
								name="type"
								fields={fields}
								labelPosition="top"
								columns={2}
							/>
							{draft.error ? <ProblemAlert error={draft.error} /> : null}
							<DialogFooter>
								<Button
									type="button"
									variant="outline"
									onClick={() => onOpenChange(false)}
								>
									Cancel
								</Button>
								<Button
									type="submit"
									disabled={value.name.trim() === "" || draft.isPending}
								>
									Save to draft
								</Button>
							</DialogFooter>
						</FieldGroup>
					</form>
				</Form>
			</DialogContent>
		</Dialog>
	);
}
