/**
 * The Connect tool's form, as the global board's card (`<ModellerApp card>`,
 * `md`), once a type is dragged onto another: the form is the body, its
 * actions the footer. Inside one model it is a new edge type for that model's draft
 * (a draft is started when there is none). Across two models it is a stitch:
 * an anchor (the same thing, joined on a property pair) or a relationship (an
 * edge type the database holds), checked against the data before it is
 * declared. An anchor whose values do not match is warned of, with the pairs
 * the data suggests for these two types.
 */

import type { ModellerCard } from "@invana/canvas-ui";
import {
	type FieldConfig,
	type FieldValues,
	Form,
	FormField,
	useForm,
} from "@invana/forms";
import { Button, StatusDot, ToggleGroup, ToggleGroupItem } from "@invana/ui";
import { useEffect, useId, useState } from "react";
import { ProblemAlert } from "@/app/ProblemAlert";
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

/** A drag inside one model: a new edge type for its draft. `null` while `pair` is not one. */
function useEdgeTypeForm({
	graph,
	model,
	pair,
	onDone,
	onLabel,
}: {
	graph: string;
	model: ModelInfo | undefined;
	pair: { from: End; to: End } | null;
	onDone: () => void;
	onLabel?: (label: string | null) => void;
}): ModellerCard | null {
	const formId = useId();
	const draft = useDraft(graph, model?.name ?? "");
	const check = useEdgeTypeCheck(graph, model?.name ?? "");
	const form = useForm<FieldValues>({
		defaultValues: { edge: { name: "", type: "" } },
	});
	const { name, type } = form.watch("edge") as { name: string; type: string };
	const relationship = type.trim() || name.trim();
	// The board's pill on the kept line: the edge type as it is being named (`POSTED →`).
	const label = pair && name.trim() ? `${name.trim()} →` : null;
	useEffect(() => {
		if (pair) onLabel?.(label);
	}, [label, pair, onLabel]);
	// A new answer from the data is asked for once the name or type changes.
	// biome-ignore lint/correctness/useExhaustiveDependencies: reset on the typed values only
	useEffect(() => check.reset(), [name, type]);
	// A new drag is a new form.
	const key = pair ? `${pair.from.type}>${pair.to.type}` : "";
	// biome-ignore lint/correctness/useExhaustiveDependencies: reset on the pair only
	useEffect(() => {
		form.reset({ edge: { name: "", type: "" } });
		draft.reset();
	}, [key]);
	if (!pair || !model) return null;
	const { from, to } = pair;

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

	return {
		label: "New edge type",
		size: "md",
		title: <span className="font-semibold">New edge type</span>,
		body: (
			<Form {...form}>
				<form
					id={formId}
					onSubmit={(e) => void submit(e).catch(() => undefined)}
					aria-label="New edge type"
					className="flex flex-col gap-3"
				>
					<p className="text-muted-foreground">
						Both ends are in {model.name}: a new edge type for its draft.
						Nothing changes until the draft is published.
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
							className="flex items-center gap-2 rounded-control border p-2.5"
						>
							<StatusDot tone={check.data.holds ? "success" : "warning"} />
							{check.data.holds
								? `The data has ${relationship} from ${from.type} to ${to.type}.`
								: `No ${relationship} from ${from.type} to ${to.type} in a sample of ${check.data.sampled.toLocaleString()}. You can still add it to the draft.`}
						</p>
					)}
					{(check.error ?? draft.error) && (
						<ProblemAlert error={check.error ?? draft.error} />
					)}
				</form>
			</Form>
		),
		footer: (
			<>
				<span className="flex-1" />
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
					form={formId}
					size="sm"
					disabled={!name.trim() || draft.isPending}
				>
					Add to the draft
				</Button>
			</>
		),
		onClose: onDone,
	};
}

/** A drag across two models: a stitch. `null` while `pair` is not one. */
function useStitchForm({
	graph,
	models,
	pair,
	onDone,
	onLabel,
}: {
	graph: string;
	models: ModelInfo[];
	pair: { from: End; to: End } | null;
	onDone: () => void;
	onLabel?: (label: string | null) => void;
}): ModellerCard | null {
	const formId = useId();
	const connection = useGraph(graph).data?.connection_id ?? "";
	const schema = useSchema(connection, !!connection && !!pair);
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
	// The board's pill on the kept line: the join as it is being picked (`≡ tag = code`), or the relationship (`FOLLOWS →`).
	const label = !pair
		? null
		: anchor
			? v.from_property && v.to_property
				? `≡ ${v.from_property} = ${v.to_property}`
				: null
			: v.name || v.type
				? `${v.name || v.type} →`
				: null;
	useEffect(() => {
		if (pair) onLabel?.(label);
	}, [label, pair, onLabel]);
	// A new answer from the data is asked for once anything it checks changes.
	// biome-ignore lint/correctness/useExhaustiveDependencies: reset on the values only
	useEffect(() => check.reset(), [kind, JSON.stringify(v)]);
	// A new drag is a new form.
	const key = pair
		? `${pair.from.model}.${pair.from.type}>${pair.to.model}.${pair.to.type}`
		: "";
	// biome-ignore lint/correctness/useExhaustiveDependencies: reset on the pair only
	useEffect(() => {
		form.reset();
		setKind("anchor");
		declare.reset();
	}, [key]);
	const unmatched =
		anchor && check.data?.matched === 0 && check.data !== undefined;
	const suggestions = useStitchSuggestions(graph, unmatched && !!pair);
	if (!pair) return null;
	const { from, to } = pair;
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

	return {
		label: "Declare a stitch",
		size: "md",
		title: <span className="font-semibold">Declare a stitch</span>,
		body: (
			<Form {...form}>
				<form
					id={formId}
					onSubmit={(e) => {
						e.preventDefault();
						declare.mutate({ op: "declare", body }, { onSuccess: onDone });
					}}
					aria-label="Declare a stitch"
					className="flex flex-col gap-3"
				>
					<p className="text-muted-foreground">
						Across {from.model} and {to.model}: a stitch, active once declared.
					</p>
					<Ends from={from} to={to} />
					<ToggleGroup
						type="single"
						value={kind}
						onValueChange={(next) =>
							next && setKind(next as StitchInput["kind"])
						}
						className="justify-start"
					>
						<ToggleGroupItem value="anchor">Anchor</ToggleGroupItem>
						<ToggleGroupItem value="relationship">Relationship</ToggleGroupItem>
					</ToggleGroup>
					<p className="text-muted-foreground">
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
						<p role="status" className={unmatched ? "text-warning" : undefined}>
							{anchor
								? `${check.data.matched} of ${check.data.from_sampled} and ${check.data.to_sampled} sampled values match.`
								: check.data.holds
									? `The data has ${v.type} relationships from ${from.type} to ${to.type}.`
									: `The data has no ${v.type} relationships from ${from.type} to ${to.type}.`}
						</p>
					)}
					{unmatched && better.length > 0 && (
						<ul aria-label="Better properties" className="flex flex-col gap-1">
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
					{failure && <ProblemAlert error={failure} />}
				</form>
			</Form>
		),
		footer: (
			<>
				<span className="flex-1" />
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
					form={formId}
					size="sm"
					disabled={!ready || !check.data || declare.isPending}
				>
					Declare
				</Button>
			</>
		),
		onClose: onDone,
	};
}

/**
 * The card for a drag from `linking.from` onto `linking.to`: a new edge type
 * inside one model, a stitch across two; `null` when no drag is pending. Call
 * it on every render.
 */
export function useConnectCard({
	graph,
	models,
	linking,
	onDone,
	onLabel,
}: {
	graph: string;
	models: ModelInfo[];
	linking: { from: End; to: End } | null;
	onDone: () => void;
	/** What the open form would make, as the board's pill on the kept line (`≡ tag = code`, `POSTED →`); `null` until it says. */
	onLabel?: (label: string | null) => void;
}): ModellerCard | null {
	const inside = !!linking && linking.from.model === linking.to.model;
	const model = inside
		? models.find((m) => m.name === linking.from.model)
		: undefined;
	const edgeType = useEdgeTypeForm({
		graph,
		model: model && drawnVersion(model) ? model : undefined,
		pair: inside ? linking : null,
		onDone,
		onLabel,
	});
	const stitch = useStitchForm({
		graph,
		models,
		pair: linking && !inside ? linking : null,
		onDone,
		onLabel,
	});
	return edgeType ?? stitch;
}
