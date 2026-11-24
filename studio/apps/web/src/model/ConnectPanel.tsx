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
	Input,
	Label,
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
} from "@invana/forms";
import { Button, StatusDot, ToggleGroup, ToggleGroupItem } from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { type FormEvent, useState } from "react";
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

function Choice({
	id,
	label,
	value,
	options,
	onChange,
}: {
	id: string;
	label: string;
	value: string | null | undefined;
	options: string[];
	onChange: (value: string) => void;
}) {
	return (
		<div className="grid gap-1.5">
			<Label htmlFor={id}>{label}</Label>
			<Select value={value ?? ""} onValueChange={onChange}>
				<SelectTrigger id={id}>
					<SelectValue placeholder="Pick one" />
				</SelectTrigger>
				<SelectContent>
					{options.map((o) => (
						<SelectItem key={o} value={o}>
							{o}
						</SelectItem>
					))}
				</SelectContent>
			</Select>
		</div>
	);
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
	const [name, setName] = useState("");
	const [type, setType] = useState("");
	const relationship = type.trim() || name.trim();
	const typed = (set: (v: string) => void) => (v: string) => {
		set(v);
		check.reset();
	};

	const submit = async (event: FormEvent) => {
		event.preventDefault();
		if (!model.draft) await draft.mutateAsync({ op: "start" });
		await draft.mutateAsync({
			op: "add-edge",
			body: {
				name: name.trim(),
				type: type.trim() || null,
				source: from.type,
				target: to.type,
				description: "",
				properties: [],
			},
		});
		onDone();
	};

	return (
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
			<div className="grid gap-1.5">
				<Label htmlFor="connect-edge-name">Name</Label>
				<Input
					id="connect-edge-name"
					value={name}
					onChange={(e) => typed(setName)(e.target.value)}
				/>
			</div>
			<div className="grid gap-1.5">
				<Label htmlFor="connect-edge-type">Type in DB</Label>
				<Input
					id="connect-edge-type"
					value={type}
					placeholder={name || "same as name"}
					onChange={(e) => typed(setType)(e.target.value)}
				/>
			</div>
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
	const [s, setS] = useState<Partial<StitchInput>>({
		kind: "anchor",
		match: "exact",
		crossable: true,
		from_model: from.model,
		from_type: from.type,
		to_model: to.model,
		to_type: to.type,
	});
	const set = (patch: Partial<StitchInput>) => {
		check.reset();
		setS((now) => ({ ...now, ...patch }));
	};
	const anchor = s.kind === "anchor";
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
	const ready = anchor ? !!s.from_property && !!s.to_property : !!s.type;
	const body = s as StitchInput;
	const failure = check.error ?? declare.error;

	return (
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
				value={s.kind}
				onValueChange={(v) => v && set({ kind: v as StitchInput["kind"] })}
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
			{anchor ? (
				<>
					<Choice
						id="connect-from-property"
						label={`${from.type} property`}
						value={s.from_property}
						options={propertiesOf(from)}
						onChange={(v) => set({ from_property: v })}
					/>
					<Choice
						id="connect-to-property"
						label={`${to.type} property`}
						value={s.to_property}
						options={propertiesOf(to)}
						onChange={(v) => set({ to_property: v })}
					/>
					<Choice
						id="connect-match"
						label="Values match"
						value={s.match === "case_insensitive" ? "in any case" : "exactly"}
						options={["exactly", "in any case"]}
						onChange={(v) =>
							set({ match: v === "exactly" ? "exact" : "case_insensitive" })
						}
					/>
				</>
			) : (
				<>
					<Choice
						id="connect-type"
						label="Relationship type in the database"
						value={s.type}
						options={(schema.data?.relationship_types ?? []).map((t) => t.name)}
						onChange={(v) => set({ type: v })}
					/>
					<div className="grid gap-1.5">
						<Label htmlFor="connect-name">Name</Label>
						<Input
							id="connect-name"
							value={s.name ?? ""}
							placeholder={s.type ?? "the type"}
							onChange={(e) => set({ name: e.target.value || null })}
						/>
					</div>
				</>
			)}

			{check.data && (
				<p
					role="status"
					className={unmatched ? "text-warning text-sm" : "text-sm"}
				>
					{anchor
						? `${check.data.matched} of ${check.data.from_sampled} and ${check.data.to_sampled} sampled values match.`
						: check.data.holds
							? `The data has ${s.type} relationships from ${from.type} to ${to.type}.`
							: `The data has no ${s.type} relationships from ${from.type} to ${to.type}.`}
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
								onClick={() =>
									set({
										from_property: g.from_property,
										to_property: g.to_property,
									})
								}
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
