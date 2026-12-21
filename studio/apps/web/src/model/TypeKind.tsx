/**
 * What kind of node type this is: its parent (`extends`) and whether it is
 * abstract. In a draft, you change the parent and the
 * Abstract switch; each saves to the draft at once. `InheritedProperties`
 * lists what the type inherits, read only, each leading to the type it comes
 * from, with the Role each has on this type.
 *
 * ```tsx
 * <TypeKind model={m} node={airline} editable onChange={(body) => save(body)} />
 * <InheritedProperties graph="airways" model={m} node={airline} roleOf={(name) => "—"} />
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
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { useEffect } from "react";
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
	roleOf,
}: {
	graph: string;
	model: ModelInfo;
	node: NodeTypeInfo;
	/** A property's Role on this type, as its table says it. */
	roleOf: (name: string) => string;
}) {
	if (node.inherited.length === 0) return null;
	const types = drawnVersion(model)?.node_types ?? [];
	const keyOf = (name: string) => types.find((t) => t.name === name)?.key;
	return (
		<section aria-labelledby="inherited-title" className="flex flex-col gap-2">
			<div className="flex items-baseline gap-2">
				<h2 id="inherited-title" className="font-semibold">
					Inherited · {node.inherited.length}
				</h2>
				<span className="text-muted-foreground text-sm">
					read only here · edit them on the type they come from
				</span>
			</div>
			<div className="overflow-x-auto">
				<Table>
					<TableHeader>
						<TableRow>
							<TableHead>Property</TableHead>
							<TableHead>Range</TableHead>
							<TableHead>Property in DB</TableHead>
							<TableHead>Flags</TableHead>
							<TableHead>Index on {node.name}</TableHead>
							<TableHead>Role</TableHead>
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
									<TableCell className="text-muted-foreground">
										{describe.index(p)}
									</TableCell>
									<TableCell className="text-muted-foreground">
										{roleOf(p.name)}
									</TableCell>
									<TableCell>
										{key ? (
											<Link
												to={modelPaths.type(graph, model.name, key)}
												className="text-primary hover:underline"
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
				Publish creates {node.extends ?? "the parent"}'s indexes on the{" "}
				{node.label} label too. A unique property is unique within {node.name},
				not across its siblings.
			</p>
		</section>
	);
}
