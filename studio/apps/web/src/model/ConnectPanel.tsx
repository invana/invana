/**
 * The Connect tool's form, in the global board's dock, once a type is dragged
 * onto another. Inside one model it is a new edge type for that model's draft
 * (a draft is started when there is none). Across two models it is a stitch:
 * an anchor (the same thing, joined on a property pair) or a relationship (an
 * edge type the database holds), checked against the data before it is
 * declared. An anchor whose values do not match is warned of, with the pairs
 * the data suggests for these two types.
 */
import {
	type FieldConfig,
	type FieldValues,
	Form,
	FormField,
	useForm,
} from "@invana/forms";
import { Button, StatusDot, ToggleGroup, ToggleGroupItem } from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useEffect, useState } from "react";
import { useSchema } from "@/connections/queries";
import { drawnVersion } from "./board";
import {
	type ModelInfo,
	type StitchInput,
	useDraft,
	useEdgeTypeCheck,
	useGraph,
	useStitch,
	useStitchCheck,
	useStitchSuggestions,
} from "./queries";

/** One end of a connection: a model and one of its node types. */
export interface End {
	model: string;
	type: string;
}

/** Both ends, read-only: what the drag named. */
function Ends({ from, to }: { from: End; to: End }) {
	return (
		<dl className="grid grid-cols-[48px_1fr] gap-y-1 text-sm">
			<dt className="text-muted-foreground">From</dt>
			<dd className="font-semibold">
				{from.model}.{from.type}
			</dd>
			<dt className="text-muted-foreground">To</dt>
			<dd className="font-semibold">
				{to.model}.{to.type}
			</dd>
		</dl>
	);
}

function EdgeTypeForm({
	graph,
	model,
	from,
	to,
	onDone,
}: {
	graph: string;
	model: ModelInfo;
	from: End;
	to: End;
	onDone: () => void;
}) {
	const draft = useDraft(graph, model.name);
	const check = useEdgeTypeCheck(graph, model.name);
	const form = useForm<FieldValues>({
		defaultValues: { edge: { name: "", type: "" } },
	});
	const { name, type } = form.watch("edge") as { name: string; type: string };
	const relationship = type.trim() || name.trim();
	// A new answer from the data is asked for once the name or type changes.
	// biome-ignore lint/correctness/useExhaustiveDependencies: reset on the typed values only
	useEffect(() => check.reset(), [name, type]);

	const submit = form.handleSubmit(async () => {
		if (!model.draft) await draft.mutateAsync({ op: "start" });
		await draft.mutateAsync({
			op: "add-edge",
			body: {
				name: name.trim(),
				type: type.trim() || null,
				source: from.type,
				target: to.type,
				description: "",
				status: "approved",
				tags: [],
				properties: [],
			},
		});
		onDone();
	});
	const fields: FieldConfig[] = [
		{ name: "name", type: "text", label: "Name", colSpan: 2 },
		{
			name: "type",
			type: "text",
			label: "Type in DB",
			placeholder: name || "same as name",
			colSpan: 2,
		},
	];

	return (
		<Form {...form}>
			<form
				onSubmit={(e) => void submit(e).catch(() => undefined)}
				aria-label="New edge type"
				className="flex flex-col gap-3 p-3"
			>
				<p className="text-muted-foreground text-sm">
					Both ends are in {model.name}: a new edge type for its draft. Nothing
					changes until the draft is published.
				</p>
				<Ends from={from} to={to} />
				<FormField.ObjectField
					control={form.control}
					name="edge"
					fields={fields}
					labelPosition="top"
					columns={2}
				/>
				{check.data && (
					<p
						role="status"
						className="flex items-center gap-2 rounded-control border p-2.5 text-sm"
					>
						<StatusDot tone={check.data.holds ? "success" : "warning"} />
						{check.data.holds
							? `The data has ${relationship} from ${from.type} to ${to.type}.`
							: `No ${relationship} from ${from.type} to ${to.type} in a sample of ${check.data.sampled.toLocaleString()}. You can still add it to the draft.`}
					</p>
				)}
				{(check.error ?? draft.error) && (
					<p role="alert" className="text-destructive text-sm">
						{problemMessage(check.error ?? draft.error)}
					</p>
				)}
				<div className="flex justify-end gap-2">
					<Button type="button" variant="outline" size="sm" onClick={onDone}>
						Cancel
					</Button>
					<Button
						type="button"
						variant="outline"
						size="sm"
						disabled={!relationship || check.isPending}
						onClick={() =>
							check.mutate({
								source: from.type,
								target: to.type,
								type: relationship,
							})
						}
					>
						Check
					</Button>
					<Button
						type="submit"
						size="sm"
						disabled={!name.trim() || draft.isPending}
					>
						Add to the draft
					</Button>
				</div>
			</form>
		</Form>
	);
}

function StitchForm({
	graph,
	models,
	from,
	to,
	onDone,
}: {
	graph: string;
	models: ModelInfo[];
	from: End;
	to: End;
	onDone: () => void;
}) {
	const connection = useGraph(graph).data?.connection_id ?? "";
	const schema = useSchema(connection, !!connection);
	const check = useStitchCheck(graph);
	const declare = useStitch(graph);
	const [kind, setKind] = useState<StitchInput["kind"]>("anchor");
	const form = useForm<FieldValues>({
		defaultValues: {
			stitch: {
				from_property: "",
				to_property: "",
				match: "exact",
				type: "",
				name: "",
			},
		},
	});
	const v = form.watch("stitch") as Record<
		"from_property" | "to_property" | "match" | "type" | "name",
		string
	>;
	const anchor = kind === "anchor";
	// A new answer from the data is asked for once anything it checks changes.
	// biome-ignore lint/correctness/useExhaustiveDependencies: reset on the values only
	useEffect(() => check.reset(), [kind, JSON.stringify(v)]);
	const unmatched =
		anchor && check.data?.matched === 0 && check.data !== undefined;
	const suggestions = useStitchSuggestions(graph, unmatched);
	const better = (suggestions.data ?? []).filter(
		(g) =>
			g.from_model === from.model &&
			g.from_type === from.type &&
			g.to_model === to.model &&
			g.to_type === to.type,
	);
	const propertiesOf = (end: End) =>
		models
			.find((m) => m.name === end.model)
			?.active_version?.node_types.find((t) => t.name === end.type)
			?.properties.map((p) => p.name) ?? [];
	const ready = anchor ? !!v.from_property && !!v.to_property : !!v.type;
	const body = {
		kind,
		match: v.match,
		crossable: true,
		from_model: from.model,
		from_type: from.type,
		to_model: to.model,
		to_type: to.type,
		...(anchor
			? { from_property: v.from_property, to_property: v.to_property }
			: { type: v.type, name: v.name || null }),
	} as StitchInput;
	const failure = check.error ?? declare.error;
	const pick = (values: string[]) =>
		values.map((o) => ({ label: o, value: o }));
	const fields: FieldConfig[] = anchor
		? [
				{
					name: "from_property",
					type: "select",
					label: `${from.type} property`,
					placeholder: "Pick one",
					options: pick(propertiesOf(from)),
				},
				{
					name: "to_property",
					type: "select",
					label: `${to.type} property`,
					placeholder: "Pick one",
					options: pick(propertiesOf(to)),
				},
				{
					name: "match",
					type: "select",
					label: "Values match",
					options: [
						{ label: "exactly", value: "exact" },
						{ label: "in any case", value: "case_insensitive" },
					],
				},
			]
		: [
				{
					name: "type",
					type: "select",
					label: "Relationship type in the database",
					placeholder: "Pick one",
					options: pick(
						(schema.data?.relationship_types ?? []).map((t) => t.name),
					),
					colSpan: 2,
				},
				{
					name: "name",
					type: "text",
					label: "Name",
					placeholder: v.type || "the type",
					colSpan: 2,
				},
			];

	return (
		<Form {...form}>
			<form
				onSubmit={(e) => {
					e.preventDefault();
					declare.mutate({ op: "declare", body }, { onSuccess: onDone });
				}}
				aria-label="Declare a stitch"
				className="flex flex-col gap-3 p-3"
			>
				<p className="text-muted-foreground text-sm">
					Across {from.model} and {to.model}: a stitch, active once declared.
				</p>
				<Ends from={from} to={to} />
				<ToggleGroup
					type="single"
					value={kind}
					onValueChange={(next) => next && setKind(next as StitchInput["kind"])}
					className="justify-start"
				>
					<ToggleGroupItem value="anchor">Anchor</ToggleGroupItem>
					<ToggleGroupItem value="relationship">Relationship</ToggleGroupItem>
				</ToggleGroup>
				<p className="text-muted-foreground text-sm">
					{anchor
						? "The two types are the same thing, joined on a property pair."
						: "An edge type the database holds between the two types."}
				</p>
				<FormField.ObjectField
					control={form.control}
					name="stitch"
					fields={fields}
					labelPosition="top"
					columns={2}
				/>

				{check.data && (
					<p
						role="status"
						className={unmatched ? "text-warning text-sm" : "text-sm"}
					>
						{anchor
							? `${check.data.matched} of ${check.data.from_sampled} and ${check.data.to_sampled} sampled values match.`
							: check.data.holds
								? `The data has ${v.type} relationships from ${from.type} to ${to.type}.`
								: `The data has no ${v.type} relationships from ${from.type} to ${to.type}.`}
					</p>
				)}
				{unmatched && better.length > 0 && (
					<ul
						aria-label="Better properties"
						className="flex flex-col gap-1 text-sm"
					>
						{better.map((g) => (
							<li
								key={`${g.from_property}:${g.to_property}`}
								className="flex items-center gap-2"
							>
								<span className="flex-1">
									{g.from_property} ≡ {g.to_property} · {g.matched} match
								</span>
								<Button
									type="button"
									variant="outline"
									size="xs"
									onClick={() => {
										form.setValue("stitch.from_property", g.from_property);
										form.setValue("stitch.to_property", g.to_property);
									}}
								>
									Use
								</Button>
							</li>
						))}
					</ul>
				)}
				{failure && (
					<p role="alert" className="text-destructive text-sm">
						{problemMessage(failure)}
					</p>
				)}
				<div className="flex justify-end gap-2">
					<Button type="button" variant="outline" size="sm" onClick={onDone}>
						Cancel
					</Button>
					<Button
						type="button"
						variant="outline"
						size="sm"
						disabled={!ready || check.isPending}
						onClick={() => check.mutate(body)}
					>
						Check
					</Button>
					<Button
						type="submit"
						size="sm"
						disabled={!ready || !check.data || declare.isPending}
					>
						Declare
					</Button>
				</div>
			</form>
		</Form>
	);
}

/** The form for a drag from `from` onto `to`: an edge type inside one model, a stitch across two. */
export function ConnectPanel({
	graph,
	models,
	from,
	to,
	onDone,
}: {
	graph: string;
	models: ModelInfo[];
	from: End;
	to: End;
	onDone: () => void;
}) {
	if (from.model === to.model) {
		const model = models.find((m) => m.name === from.model);
		if (!model || !drawnVersion(model)) return null;
		return (
			<EdgeTypeForm
				key={`${from.type}>${to.type}`}
				graph={graph}
				model={model}
				from={from}
				to={to}
				onDone={onDone}
			/>
		);
	}
	return (
		<StitchForm
			key={`${from.model}.${from.type}>${to.model}.${to.type}`}
			graph={graph}
			models={models}
			from={from}
			to={to}
			onDone={onDone}
		/>
	);
}
