/**
 * Declare a stitch: its kind, its two ends (a model and a node type each, from
 * the models' active versions), and for an anchor the property pair and how
 * values compare, for a relationship the type the database holds between them.
 * Check asks the engine what it would join before it is saved: how many of the
 * sampled values match, or whether the data has the relationship.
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
import {
	Button,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	ToggleGroup,
	ToggleGroupItem,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useState } from "react";
import { useSchema } from "@/connections/queries";
import {
	type StitchInput,
	useGlobalModel,
	useGraph,
	useStitch,
	useStitchCheck,
} from "./queries";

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

export function DeclareStitchDialog({
	graph,
	start,
	onClose,
}: {
	graph: string;
	start: Partial<StitchInput>;
	onClose: () => void;
}) {
	const board = useGlobalModel(graph);
	const connection = useGraph(graph).data?.connection_id ?? "";
	const schema = useSchema(connection, !!connection);
	const check = useStitchCheck(graph);
	const declare = useStitch(graph);
	const [s, setS] = useState<Partial<StitchInput>>({
		kind: "anchor",
		match: "exact",
		crossable: true,
		...start,
	});
	const set = (patch: Partial<StitchInput>) => {
		check.reset();
		setS((now) => ({ ...now, ...patch }));
	};

	const models = (board.data?.models ?? []).filter((m) => m.active_version);
	const typesOf = (model?: string | null) =>
		models.find((m) => m.name === model)?.active_version?.node_types ?? [];
	const propertiesOf = (model?: string | null, type?: string | null) =>
		typesOf(model)
			.find((t) => t.name === type)
			?.properties.map((p) => p.name) ?? [];
	const anchor = s.kind === "anchor";
	const ready =
		!!s.from_model &&
		!!s.from_type &&
		!!s.to_model &&
		!!s.to_type &&
		(anchor ? !!s.from_property && !!s.to_property : !!s.type);
	const body = s as StitchInput;
	const failure = check.error ?? declare.error;

	return (
		<Dialog open onOpenChange={(open) => !open && onClose()}>
			<DialogContent className="sm:max-w-xl">
				<DialogHeader>
					<DialogTitle>Declare a stitch</DialogTitle>
					<DialogDescription>
						It joins two models of {graph} and is active at once.
					</DialogDescription>
				</DialogHeader>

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

				<div className="grid grid-cols-2 gap-3">
					<Choice
						id="stitch-from-model"
						label="From model"
						value={s.from_model}
						options={models.map((m) => m.name)}
						onChange={(v) =>
							set({
								from_model: v,
								from_type: undefined,
								from_property: undefined,
							})
						}
					/>
					<Choice
						id="stitch-to-model"
						label="To model"
						value={s.to_model}
						options={models.map((m) => m.name)}
						onChange={(v) =>
							set({ to_model: v, to_type: undefined, to_property: undefined })
						}
					/>
					<Choice
						id="stitch-from-type"
						label="From type"
						value={s.from_type}
						options={typesOf(s.from_model).map((t) => t.name)}
						onChange={(v) => set({ from_type: v, from_property: undefined })}
					/>
					<Choice
						id="stitch-to-type"
						label="To type"
						value={s.to_type}
						options={typesOf(s.to_model).map((t) => t.name)}
						onChange={(v) => set({ to_type: v, to_property: undefined })}
					/>
					{anchor ? (
						<>
							<Choice
								id="stitch-from-property"
								label="From property"
								value={s.from_property}
								options={propertiesOf(s.from_model, s.from_type)}
								onChange={(v) => set({ from_property: v })}
							/>
							<Choice
								id="stitch-to-property"
								label="To property"
								value={s.to_property}
								options={propertiesOf(s.to_model, s.to_type)}
								onChange={(v) => set({ to_property: v })}
							/>
							<Choice
								id="stitch-match"
								label="Values match"
								value={
									s.match === "case_insensitive" ? "in any case" : "exactly"
								}
								options={["exactly", "in any case"]}
								onChange={(v) =>
									set({
										match: v === "exactly" ? "exact" : "case_insensitive",
									})
								}
							/>
						</>
					) : (
						<>
							<Choice
								id="stitch-type"
								label="Relationship type in the database"
								value={s.type}
								options={(schema.data?.relationship_types ?? []).map(
									(t) => t.name,
								)}
								onChange={(v) => set({ type: v })}
							/>
							<div className="grid gap-1.5">
								<Label htmlFor="stitch-name">Name</Label>
								<Input
									id="stitch-name"
									value={s.name ?? ""}
									placeholder={s.type ?? "the type"}
									onChange={(e) => set({ name: e.target.value || null })}
								/>
							</div>
						</>
					)}
				</div>

				{check.data && (
					<p role="status" className="text-sm">
						{anchor
							? `${check.data.matched} of ${check.data.from_sampled} and ${check.data.to_sampled} sampled values match.`
							: check.data.holds
								? `The data has ${s.type} relationships from ${s.from_type} to ${s.to_type}.`
								: `The data has no ${s.type} relationships from ${s.from_type} to ${s.to_type}.`}
					</p>
				)}
				{failure && (
					<p role="alert" className="text-destructive text-sm">
						{problemMessage(failure)}
					</p>
				)}

				<DialogFooter>
					<Button variant="outline" onClick={onClose}>
						Cancel
					</Button>
					<Button
						variant="outline"
						disabled={!ready || check.isPending}
						onClick={() => check.mutate(body)}
					>
						Check
					</Button>
					<Button
						disabled={!ready || declare.isPending}
						onClick={() =>
							declare.mutate({ op: "declare", body }, { onSuccess: onClose })
						}
					>
						Declare
					</Button>
				</DialogFooter>
			</DialogContent>
		</Dialog>
	);
}
