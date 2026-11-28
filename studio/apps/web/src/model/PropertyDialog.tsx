/**
 * Add or edit one property of a type in the draft: its range, the key it maps
 * to in the database, its flags, and the index publishing creates. Which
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
	key: Boolean(p.key),
	required: Boolean(p.required),
	unique: Boolean(p.unique),
	multivalued: Boolean(p.multivalued),
});
const blank = () => toForm(newProperty({ name: "" }));

export function PropertyDialog({
	owner,
	initial,
	open,
	onOpenChange,
	onSave,
	pending,
	error,
}: {
	owner: string;
	/** The property being edited; `null` adds one. */
	initial: Property | null;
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
							{(p.key || p.unique) && (
								<p className="text-muted-foreground text-xs">
									A key or unique property gets a uniqueness constraint, which
									serves as its range index.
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
								<Button type="submit" disabled={!p.name.trim() || pending}>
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
