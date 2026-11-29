/** Add a node type or an edge type to a model's draft. */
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
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useEffect } from "react";
import { type ModelInfo, newProperty, useDraft } from "./queries";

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
							{error ? (
								<p role="alert" className="text-destructive text-sm">
									{problemMessage(error)}
								</p>
							) : null}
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
				draft.mutate(
					{
						op: "add-node",
						body: {
							name: name.trim(),
							label: label.trim() || null,
							description: "",
							abstract: false,
							status: "approved",
							tags: [],
							properties: [
								newProperty({ name: "id", key: true, required: true }),
							],
						},
					},
					{ onSuccess: () => onOpenChange(false) },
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
				draft.mutate(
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
					{ onSuccess: () => onOpenChange(false) },
				)
			}
		/>
	);
}
