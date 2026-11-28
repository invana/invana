/**
 * What kind of node type this is: its parent (`extends`) and whether it is
 * abstract. In a draft, you change the parent and the
 * Abstract switch; each saves to the draft at once. `InheritedProperties`
 * lists what the type inherits, read only, each leading to the type it comes
 * from. `TypeGeo` picks the two numbers that place its nodes on a map (`geo`),
 * offering the engine's suggested pair; an inherited one shows where it is from.
 *
 * ```tsx
 * <TypeKind model={m} node={airline} editable onChange={(body) => save(body)} />
 * <TypeGeo node={airport} editable onChange={(body) => save(body)} />
 * <InheritedProperties graph="airways" model={m} node={airline} />
 * ```
 */
import {
	type FieldConfig,
	type FieldValues,
	Form,
	FormField,
	useForm,
} from "@invana/forms";
import {
	Button,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { drawnVersion } from "./board";
import { describe } from "./describe";
import { modelPaths } from "./paths";
import type { ModelInfo, NodeTypeInfo } from "./queries";

const NONE = "__none__";

/** The node types ``node`` may extend: any of its model's but itself and those below it. */
function parentsFor(model: ModelInfo, node: NodeTypeInfo): NodeTypeInfo[] {
	const types = drawnVersion(model)?.node_types ?? [];
	const below = new Set<string>([node.name]);
	let grew = true;
	while (grew) {
		grew = false;
		for (const t of types)
			if (t.extends && below.has(t.extends) && !below.has(t.name)) {
				below.add(t.name);
				grew = true;
			}
	}
	return types.filter((t) => !below.has(t.name));
}

export function TypeKind({
	model,
	node,
	editable,
	onChange,
}: {
	model: ModelInfo;
	node: NodeTypeInfo;
	editable: boolean;
	onChange: (body: { extends?: string | null; abstract?: boolean }) => void;
}) {
	const form = useForm<FieldValues>({
		defaultValues: {
			kind: { extends: node.extends ?? NONE, abstract: node.abstract },
		},
	});
	// What was saved is what the form shows; a reset in code does not call onFieldChange.
	useEffect(() => {
		form.reset({
			kind: { extends: node.extends ?? NONE, abstract: node.abstract },
		});
	}, [node.extends, node.abstract, form]);
	const fields: FieldConfig[] = [
		{
			name: "extends",
			type: "select",
			label: "Extends",
			description: `A node type of ${model.name}. Reads of the parent include this type.`,
			disabled: !editable,
			options: [
				{ label: "No parent", value: NONE },
				...parentsFor(model, node).map((t) => ({
					label: t.name,
					value: t.name,
				})),
			],
		},
		{
			name: "abstract",
			type: "boolean",
			control: "switch",
			label: "Abstract",
			description: "No records of its own, only its subtypes'.",
			disabled: !editable,
		},
	];
	return (
		<section aria-label="Kind of type" className="rounded-control border p-3">
			<Form {...form}>
				<FormField.ObjectField
					control={form.control}
					name="kind"
					fields={fields}
					labelPosition="top"
					columns={2}
					onFieldChange={(name, value) =>
						onChange(
							name === "extends"
								? { extends: value === NONE ? null : String(value) }
								: { abstract: value === true },
						)
					}
				/>
			</Form>
		</section>
	);
}

export function InheritedProperties({
	graph,
	model,
	node,
}: {
	graph: string;
	model: ModelInfo;
	node: NodeTypeInfo;
}) {
	if (node.inherited.length === 0) return null;
	const types = drawnVersion(model)?.node_types ?? [];
	const keyOf = (name: string) => types.find((t) => t.name === name)?.key;
	return (
		<section aria-labelledby="inherited-title" className="flex flex-col gap-2">
			<h2 id="inherited-title" className="font-semibold">
				Inherited · {node.inherited.length}
			</h2>
			<div className="overflow-x-auto rounded-control border">
				<Table>
					<TableHeader>
						<TableRow>
							<TableHead>Property</TableHead>
							<TableHead>Range</TableHead>
							<TableHead>Property in DB</TableHead>
							<TableHead>Flags</TableHead>
							<TableHead>From</TableHead>
						</TableRow>
					</TableHeader>
					<TableBody>
						{node.inherited.map(({ source, property: p }) => {
							const key = keyOf(source);
							return (
								<TableRow key={`${source}.${p.name}`}>
									<TableCell className="text-muted-foreground">
										{p.name}
									</TableCell>
									<TableCell className="text-muted-foreground">
										{p.range ?? "string"}
									</TableCell>
									<TableCell className="font-mono text-muted-foreground">
										{p.property ?? p.name}
									</TableCell>
									<TableCell className="text-muted-foreground">
										{describe.flags(p)}
									</TableCell>
									<TableCell>
										{key ? (
											<Link
												to={modelPaths.type(graph, model.name, key)}
												className="hover:underline"
											>
												{source}
											</Link>
										) : (
											source
										)}
									</TableCell>
								</TableRow>
							);
						})}
					</TableBody>
				</Table>
			</div>
			<p className="text-muted-foreground text-sm">
				Edit them on the type they come from. Publish makes their indexes on
				this type's label too; a unique one is unique within each label, not
				across its siblings.
			</p>
		</section>
	);
}

type Geo = { lat: string; lon: string };
const NUMBERS = new Set(["float", "int"]);

/** Where a node type's nodes are: its latitude and longitude, both or neither, saved to the draft. */
export function TypeGeo({
	node,
	editable,
	onChange,
}: {
	node: NodeTypeInfo;
	editable: boolean;
	onChange: (body: { geo: Geo | null }) => void;
}) {
	const numbers = [
		...node.inherited.map((i) => i.property),
		...node.properties,
	].filter((p) => NUMBERS.has(p.range ?? "string") && !p.multivalued);
	const saved = node.geo
		? { lat: node.geo.lat ?? "", lon: node.geo.lon ?? "" }
		: null;
	const [half, setHalf] = useState<Partial<Geo> | null>(null);
	const shown = half ?? saved ?? {};
	const pick = (side: keyof Geo, value: string) => {
		const next = { ...shown, [side]: value === NONE ? undefined : value };
		if (next.lat && next.lon) {
			setHalf(null);
			onChange({ geo: { lat: next.lat, lon: next.lon } });
		} else if (!next.lat && !next.lon) {
			setHalf(null);
			onChange({ geo: null });
		} else setHalf(next);
	};
	const suggested = node.geo_suggested;
	const form = useForm<FieldValues>({
		defaultValues: { geo: { lat: NONE, lon: NONE } },
	});
	// The form shows what is saved, or the half a person has picked so far.
	useEffect(() => {
		form.reset({
			geo: { lat: shown.lat || NONE, lon: shown.lon || NONE },
		});
	}, [shown.lat, shown.lon, form]);
	const fields: FieldConfig[] = (["lat", "lon"] as const).map(
		(side): FieldConfig => ({
			name: side,
			type: "select",
			label: side === "lat" ? "Latitude" : "Longitude",
			disabled: !editable || numbers.length === 0,
			options: [
				{ label: "None", value: NONE },
				...numbers.map((p) => ({ label: p.name, value: p.name })),
			],
		}),
	);
	return (
		<section
			aria-label="Geo"
			className="grid gap-y-3 rounded-control border p-3"
		>
			<Form {...form}>
				<FormField.ObjectField
					control={form.control}
					name="geo"
					fields={fields}
					labelPosition="top"
					columns={2}
					onFieldChange={(name, value) =>
						pick(name as keyof Geo, String(value))
					}
				/>
			</Form>
			<div className="grid content-start gap-1.5 text-sm">
				<p className="text-muted-foreground">
					{node.geo_from
						? `Inherited from ${node.geo_from}; pick both to set its own.`
						: half
							? "Pick both, or neither."
							: "Places its nodes on a map, and a World's box filters by it."}
				</p>
				{editable && !node.geo && suggested?.lat && suggested.lon && (
					<Button
						type="button"
						variant="outline"
						size="sm"
						className="justify-self-start"
						onClick={() =>
							onChange({
								geo: { lat: suggested.lat ?? "", lon: suggested.lon ?? "" },
							})
						}
					>
						Use {suggested.lat}, {suggested.lon}
					</Button>
				)}
			</div>
		</section>
	);
}
