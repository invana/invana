/**
 * Add or edit one property of a node type in the draft, in a centred modal, as
 * canvas board *airport, a node type* draws it: its name, the key it maps to in
 * the database, its range (*was string* when the draft changed it), its
 * **Role**, its flags, its constraint, and its status and tags. A property the
 * draft changed says *changed in draft* beside the title. Remove takes it out
 * of the draft; Revert to v*N* fills the form from the active version. Nothing
 * is written until Save to draft.
 *
 * A Role of *geo · latitude* or *geo · longitude* is the type's `geo` shown on
 * a property, so the page saves it with the type: the modal only reports the
 * pick. There is no *time* role: which property a World's time window reads
 * is the World's choice.
 *
 * ```tsx
 * <PropertyModal graph="airways" owner="airport" initial={opened} role="none" … onSave={(p, role) => save(p, role)} />
 * ```
 */
import {
	type FieldConfig,
	FieldGroup,
	type FieldValues,
	Form,
	FormField,
	Input,
	Label,
	useForm,
} from "@invana/forms";
import {
	Button,
	Dialog,
	DialogBody,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	ToggleGroup,
	ToggleGroupItem,
} from "@invana/ui";
import { Trash2 } from "lucide-react";
import { useEffect } from "react";
import { ProblemAlert } from "@/app/ProblemAlert";
import { newProperty, type Property } from "./queries";
import { useSchemaSlots } from "./SchemaSlots";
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
const STATUSES = ["proposed", "approved", "deprecated"] as const;
const FLAGS = [
	["key", "Key"],
	["required", "Required"],
	["unique", "Unique"],
	["multivalued", "Many values"],
] as const;
/** The ranges a constraint bounds, with what its two ends are called. */
const BOUNDED: Record<string, [string, string]> = {
	int: ["Least", "Most"],
	float: ["Least", "Most"],
	money: ["Least", "Most"],
	date: ["Earliest", "Latest"],
	datetime: ["Earliest", "Latest"],
};
const NUMBERS = new Set(["int", "float", "money"]);

/** What a property does for its type: nothing, or one half of the type's `geo`. */
export type Role = "none" | "lat" | "lon";

/** What the form holds for a property: its editable parts, the enum's values and the bounds as text. */
interface PropertyForm {
	name: string;
	property: string;
	range: string;
	index: string;
	values: string;
	status: string;
	tags: string[];
	role: Role;
	key: boolean;
	required: boolean;
	unique: boolean;
	multivalued: boolean;
	min: string;
	max: string;
}

const toForm = (p: Property, role: Role): PropertyForm => ({
	name: p.name,
	property: p.property ?? "",
	range: p.range ?? "string",
	index: p.index ?? "none",
	values: (p.values ?? []).join(", "),
	status: p.status ?? "approved",
	tags: p.tags ?? [],
	role,
	key: Boolean(p.key),
	required: Boolean(p.required),
	unique: Boolean(p.unique),
	multivalued: Boolean(p.multivalued),
	min: p.constraint?.min == null ? "" : String(p.constraint.min),
	max: p.constraint?.max == null ? "" : String(p.constraint.max),
});

/** A blank property's form, for Add property. */
const blank = () => toForm(newProperty({ name: "" }), "none");

/** A bound as typed, as the range stores it: a number for a number, else the text; empty is none. */
function bound(range: string, text: string): number | string | null {
	const t = text.trim();
	if (!t) return null;
	return NUMBERS.has(range) && !Number.isNaN(Number(t)) ? Number(t) : t;
}

export function PropertyModal({
	graph,
	owner,
	note,
	initial,
	role,
	active,
	activeVersion,
	taken,
	open,
	onOpenChange,
	onSave,
	onRemove,
	pending,
	error,
}: {
	graph: string;
	owner: string;
	/** What the draft did to the property (`changed in draft`), beside the title. */
	note?: string;
	/** The property being edited; `null` adds one. */
	initial: Property | null;
	/** Its role now: the half of the type's `geo` it is, if any. */
	role: Role;
	/** The same property in the active version, for *was* and Revert; none for a new one. */
	active: Property | null;
	/** The active version's number, for Revert to v*N*. */
	activeVersion: number | null;
	/** The owner's properties, by name: a new name may not be one of them. */
	taken: string[];
	open: boolean;
	onOpenChange: (open: boolean) => void;
	onSave: (property: Property, role: Role) => void;
	/** Take the property out of the draft. */
	onRemove: () => void;
	pending: boolean;
	error: unknown;
}) {
	const form = useForm<FieldValues>({ defaultValues: { property: blank() } });
	const p = form.watch("property") as PropertyForm;
	const clash =
		p.name.trim() !== initial?.name && taken.includes(p.name.trim());

	// Each opening starts from the property being edited, or a blank one.
	useEffect(() => {
		if (open)
			form.reset({
				property: initial ? toForm(initial, role) : blank(),
			});
	}, [open, initial, role, form]);

	const options = (values: readonly string[]) =>
		values.map((v) => ({ label: v, value: v }));
	const extraFields = useSchemaSlots().propertyFields ?? [];
	const canPlace =
		NUMBERS.has(p.range) && p.range !== "money" && !p.multivalued;
	const ends = BOUNDED[p.range];
	const top: FieldConfig[] = [
		{ name: "name", type: "text", label: "Name", autoFocus: true },
		{
			name: "property",
			type: "text",
			label: "Property in DB",
			placeholder: p.name || "same as name",
		},
		{
			name: "range",
			type: "select",
			label: "Range",
			options: options(RANGES),
			description:
				active && (active.range ?? "string") !== p.range
					? `was ${active.range ?? "string"}`
					: undefined,
		},
		...extraFields,
		...(p.range === "enum"
			? ([
					{
						name: "values",
						type: "text",
						label: "Values, comma separated",
					},
				] satisfies FieldConfig[])
			: []),
	];
	const flags: FieldConfig[] = FLAGS.map(
		([flag, label]): FieldConfig => ({
			name: flag,
			type: "boolean",
			control: "switch",
			label,
		}),
	);
	const standing: FieldConfig[] = [
		{
			name: "status",
			type: "select",
			label: "Status",
			options: options(STATUSES),
		},
	];
	const set = (name: keyof PropertyForm, value: string) =>
		form.setValue(`property.${name}`, value, { shouldDirty: true });

	const submit = form.handleSubmit(() => {
		const enumValues = p.values
			.split(",")
			.map((v) => v.trim())
			.filter(Boolean);
		const min = ends ? bound(p.range, p.min) : null;
		const max = ends ? bound(p.range, p.max) : null;
		const kept = initial?.constraint ?? null;
		const constraint =
			min !== null || max !== null || kept?.values?.length
				? { ...(kept ?? {}), min, max }
				: null;
		onSave(
			{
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
				constraint,
			},
			canPlace ? p.role : "none",
		);
	});

	return (
		<Dialog open={open} onOpenChange={onOpenChange}>
			<DialogContent className="sm:max-w-[560px]">
				<Form {...form}>
					<form onSubmit={submit} className="flex min-h-0 flex-col">
						<DialogHeader>
							<DialogTitle className="flex flex-wrap items-baseline gap-2">
								{initial
									? `Edit property · ${owner}.${initial.name}`
									: `New property on ${owner}`}
								{note && (
									<span className="font-normal text-sm text-warning">
										{note}
									</span>
								)}
							</DialogTitle>
							<DialogDescription className="sr-only">
								Saved to the draft; nothing changes until it is published.
							</DialogDescription>
						</DialogHeader>
						<DialogBody className="max-h-[70vh] overflow-auto">
							<FieldGroup>
								<FormField.ObjectField
									control={form.control}
									name="property"
									fields={top}
									labelPosition="top"
									columns={1}
								/>
								{clash && (
									<p role="alert" className="text-destructive text-sm">
										{owner} already has a property named {p.name.trim()}.
									</p>
								)}
								<div className="flex flex-col gap-1.5">
									<Label id="role-label">Role</Label>
									<ToggleGroup
										type="single"
										variant="outline"
										aria-labelledby="role-label"
										value={p.role}
										disabled={!canPlace}
										onValueChange={(v) => v && set("role", v)}
										className="w-full"
									>
										<ToggleGroupItem value="none" className="flex-1">
											none
										</ToggleGroupItem>
										<ToggleGroupItem value="lat" className="flex-1">
											geo · latitude
										</ToggleGroupItem>
										<ToggleGroupItem value="lon" className="flex-1">
											geo · longitude
										</ToggleGroupItem>
									</ToggleGroup>
									<p className="text-muted-foreground text-sm">
										{canPlace
											? p.role === "none"
												? `A World's time window is picked in the World, not here.`
												: `Places ${owner} on a map, with the type's other geo property.`
											: "Only a whole or decimal number, one value, places a type on a map."}
									</p>
								</div>
								<FormField.ObjectField
									control={form.control}
									name="property"
									fields={flags}
									labelPosition="side"
									columns={1}
								/>
								{ends && (
									<div className="flex flex-col gap-1.5">
										<Label htmlFor="constraint-min">Constraint</Label>
										<div className="flex items-center gap-2">
											<Input
												id="constraint-min"
												aria-label={ends[0]}
												placeholder="any"
												value={p.min}
												onChange={(e) => set("min", e.target.value)}
											/>
											<span className="text-muted-foreground text-sm">to</span>
											<Input
												aria-label={ends[1]}
												placeholder="any"
												value={p.max}
												onChange={(e) => set("max", e.target.value)}
											/>
										</div>
									</div>
								)}
								<FormField.ObjectField
									control={form.control}
									name="property"
									fields={standing}
									labelPosition="top"
									columns={1}
								/>
								<div className="flex flex-col gap-1.5">
									<Label htmlFor="property-tags">Tags</Label>
									<TagsField
										graph={graph}
										id="property-tags"
										value={p.tags}
										onChange={(tags) =>
											form.setValue("property.tags", tags, {
												shouldDirty: true,
											})
										}
									/>
								</div>
								{error != null && <ProblemAlert error={error} />}
							</FieldGroup>
						</DialogBody>
						<DialogFooter className="items-center sm:justify-between">
							<div className="flex items-center gap-1">
								{initial && (
									<Button
										type="button"
										variant="ghost"
										size="sm"
										onClick={onRemove}
										disabled={pending}
									>
										<Trash2 /> Remove
									</Button>
								)}
								{active && activeVersion !== null && (
									<Button
										type="button"
										variant="ghost"
										size="sm"
										onClick={() =>
											form.reset({ property: toForm(active, p.role) })
										}
									>
										Revert to v{activeVersion}
									</Button>
								)}
							</div>
							<div className="flex items-center gap-2">
								<Button
									type="button"
									variant="outline"
									size="sm"
									onClick={() => onOpenChange(false)}
								>
									Cancel
								</Button>
								<Button
									type="submit"
									size="sm"
									disabled={!p.name.trim() || clash || pending}
								>
									Save to draft
								</Button>
							</div>
						</DialogFooter>
					</form>
				</Form>
			</DialogContent>
		</Dialog>
	);
}
