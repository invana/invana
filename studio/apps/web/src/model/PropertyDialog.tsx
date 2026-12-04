/**
 * Add or edit one property of a type in the draft: its range, the key it maps
 * to in the database, its flags, the index publishing creates, its status and
 * its tags. Which
 * property a World's window or box reads is the World's choice, not the model's.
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
	Button,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
} from "@invana/ui";
import { useEffect } from "react";
import { newProperty, type Property } from "./queries";
import { TagsField } from "./standing";

const RANGES = [
	"string",
	"int",
	"float",
	"bool",
	"date",
	"datetime",
	"point",
	"money",
	"enum",
] as const;
const INDEXES = ["none", "range", "text", "point"] as const;
const STATUSES = ["proposed", "approved", "deprecated"] as const;
const FLAGS = [
	["key", "Key"],
	["required", "Required"],
	["unique", "Unique"],
	["multivalued", "Many values"],
] as const;

/** What the form holds for a property: its editable parts, the enum's values as one line of text. */
interface PropertyForm {
	name: string;
	property: string;
	range: string;
	index: string;
	values: string;
	status: string;
	tags: string[];
	key: boolean;
	required: boolean;
	unique: boolean;
	multivalued: boolean;
}

const toForm = (p: Property): PropertyForm => ({
	name: p.name,
	property: p.property ?? "",
	range: p.range ?? "string",
	index: p.index ?? "none",
	values: (p.values ?? []).join(", "),
	status: p.status ?? "approved",
	tags: p.tags ?? [],
	key: Boolean(p.key),
	required: Boolean(p.required),
	unique: Boolean(p.unique),
	multivalued: Boolean(p.multivalued),
});
const blank = () => toForm(newProperty({ name: "" }));

export function PropertyDialog({
	graph,
	owner,
	initial,
	taken,
	open,
	onOpenChange,
	onSave,
	pending,
	error,
}: {
	graph: string;
	owner: string;
	/** The property being edited; `null` adds one. */
	initial: Property | null;
	/** The owner's properties, by name: a new name may not be one of them. */
	taken: string[];
	open: boolean;
	onOpenChange: (open: boolean) => void;
	onSave: (property: Property) => void;
	pending: boolean;
	error: string | null;
}) {
	const form = useForm<FieldValues>({
		defaultValues: { property: blank() },
	});
	const p = form.watch("property") as PropertyForm;
	const clash =
		p.name.trim() !== initial?.name && taken.includes(p.name.trim());

	// Each opening starts from the property being edited, or a blank one.
	useEffect(() => {
		if (open) form.reset({ property: initial ? toForm(initial) : blank() });
	}, [open, initial, form]);

	const options = (values: readonly string[]) =>
		values.map((v) => ({ label: v, value: v }));
	const fields: FieldConfig[] = [
		{ name: "name", type: "text", label: "Name", autoFocus: true },
		{
			name: "property",
			type: "text",
			label: "Property in DB",
			placeholder: p.name || "same as name",
		},
		{ name: "range", type: "select", label: "Range", options: options(RANGES) },
		{
			name: "index",
			type: "select",
			label: "Index",
			options: options(INDEXES),
		},
		{
			name: "status",
			type: "select",
			label: "Status",
			options: options(STATUSES),
		},
		...(p.range === "enum"
			? ([
					{
						name: "values",
						type: "text",
						label: "Values, comma separated",
						colSpan: 2,
					},
				] satisfies FieldConfig[])
			: []),
		...FLAGS.map(
			([flag, label]): FieldConfig => ({
				name: flag,
				type: "boolean",
				control: "switch",
				label,
			}),
		),
	];

	const submit = form.handleSubmit(() => {
		const enumValues = p.values
			.split(",")
			.map((v) => v.trim())
			.filter(Boolean);
		onSave({
			...(initial ?? newProperty({ name: "" })),
			name: p.name.trim(),
			property: p.property.trim() || null,
			range: p.range as Property["range"],
			index: p.index as Property["index"],
			key: p.key,
			required: p.required,
			unique: p.unique,
			multivalued: p.multivalued,
			values: p.range === "enum" ? enumValues : [],
			status: p.status as Property["status"],
			tags: p.tags,
		});
	});

	return (
		<Dialog open={open} onOpenChange={onOpenChange}>
			<DialogContent className="sm:max-w-lg">
				<Form {...form}>
					<form onSubmit={submit}>
						<FieldGroup>
							<DialogHeader>
								<DialogTitle>
									{initial
										? `Edit property · ${owner}.${initial.name}`
										: `New property on ${owner}`}
								</DialogTitle>
								<DialogDescription>
									Saved to the draft; nothing changes until it is published.
								</DialogDescription>
							</DialogHeader>
							<FormField.ObjectField
								control={form.control}
								name="property"
								fields={fields}
								labelPosition="top"
								columns={2}
							/>
							<div className="flex flex-col gap-1.5">
								<label htmlFor="property-tags" className="font-medium text-sm">
									Tags
								</label>
								<TagsField
									graph={graph}
									id="property-tags"
									value={p.tags}
									onChange={(tags) => form.setValue("property.tags", tags)}
								/>
							</div>
							{(p.key || p.unique) && (
								<p className="text-muted-foreground text-xs">
									A key or unique property gets a uniqueness constraint, which
									serves as its range index.
								</p>
							)}
							{clash && (
								<p role="alert" className="text-destructive text-sm">
									{owner} already has a property named {p.name.trim()}.
								</p>
							)}
							{error && (
								<p role="alert" className="text-destructive text-sm">
									{error}
								</p>
							)}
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
									disabled={!p.name.trim() || clash || pending}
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
