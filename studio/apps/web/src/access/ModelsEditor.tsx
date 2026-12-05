/**
 * What a policy lets through of the person's models, field by field, on the fields ladder (Hidden · Metadata
 * only · Masked · Readable). The policy's Models tab and the New policy wizard's first step both edit with it.
 *
 * | Piece | Edits |
 * |---|---|
 * | `LadderLegend` | nothing: the ladder's rungs and what each lets through |
 * | `ModelChoices` | which models the policy covers, from every Graph; a model not picked is Hidden |
 * | `ModelsEditor` | per covered model, the level of fields not listed, and each listed field's level |
 * | `ModelFieldsPanel` | the same for one model, as New policy's first step shows it: no Which records, no preview |
 *
 *     <ModelChoices value={draft} onChange={setDraft} />
 *     <ModelsEditor value={draft} onChange={setDraft} why={suggestion.why} />
 *
 * Without `onChange` every control is read-only (the starter). A field's kind is the model's published
 * version's. Each node type says which of its records the policy reaches (`WhichRecords`), and each model
 * shows one record as a tool call would carry it (`RecordPreview`).
 */

import {
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
} from "@invana/forms";
import {
	ACCESS_LADDERS,
	type AccessLadder,
	AccessLevelPicker,
	type AccessTone,
	Button,
	Eyebrow,
	PanelBox,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { X } from "lucide-react";
import { Fragment } from "react";
import { ErrorAlert, Loading } from "@/app/states";
import { useModel } from "@/model/queries";
import { ChoiceList, modelLabel, StepPanel, Suggested } from "./parts";
import {
	type CatalogModel,
	type Level,
	type Policy,
	type PolicyIn,
	useModelCatalog,
} from "./queries";
import { RecordPreview, WhichRecords } from "./WhichRecords";

/** What each rung lets an LLM or a tool have. */
const RUNG_SAYS: Record<string, string> = {
	hidden: "not sent, not even its name",
	metadata_only: "its name and kind, never a value",
	masked: "people see •••, LLMs and tools get a stand-in",
	readable: "the real value",
	none: "not listed or opened",
	read: "list and open",
	read_write: "also create, change and delete",
};

/** A rung's colour as a swatch and as text: the tone the kit gives it, never chosen here. */
const SWATCH: Record<AccessTone, { bg: string; text: string }> = {
	destructive: { bg: "bg-destructive", text: "text-destructive" },
	muted: { bg: "bg-muted-foreground", text: "text-muted-foreground" },
	info: { bg: "bg-info", text: "text-info" },
	warning: { bg: "bg-warning", text: "text-warning" },
};

export function LadderLegend({ ladder }: { ladder: AccessLadder }) {
	return (
		<div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
			<Eyebrow>The ladder</Eyebrow>
			{ACCESS_LADDERS[ladder].map((rung) => (
				<span key={rung.level} className="flex items-center gap-1.5">
					<span
						aria-hidden
						className={`size-2.5 shrink-0 rounded-[2px] ${SWATCH[rung.tone].bg}`}
					/>
					<b className={SWATCH[rung.tone].text}>{rung.label}</b>
					<span className="text-muted-foreground">{RUNG_SAYS[rung.level]}</span>
				</span>
			))}
		</div>
	);
}

interface EditorProps {
	value: PolicyIn;
	/** Left out: read-only. */
	onChange?: (next: PolicyIn) => void;
	/** A drafted row's target → the words it came from. */
	why?: Record<string, string>;
	/** The fields the Graph's people rules lower, at the most they let through (`PolicyOut.people`). */
	people?: Policy["people"];
}

const covers = (value: PolicyIn, c: CatalogModel) =>
	value.models.some((m) => m.graph === c.graph && m.model === c.model.name);

/** Add or drop a model; a dropped model's fields go with it. A model added starts at Metadata only. */
function toggleModel(value: PolicyIn, c: CatalogModel, on: boolean): PolicyIn {
	if (on)
		return {
			...value,
			models: [
				...value.models,
				{ graph: c.graph, model: c.model.name, default_level: "metadata_only" },
			],
		};
	const prefix = `${c.model.name}.`;
	return {
		...value,
		models: value.models.filter(
			(m) => !(m.graph === c.graph && m.model === c.model.name),
		),
		fields: value.fields.filter(
			(f) => !(f.graph === c.graph && f.target.startsWith(prefix)),
		),
	};
}

/** Every model of every Graph of the person, a checkbox each. */
export function ModelChoices({ value, onChange, why }: EditorProps) {
	const catalog = useModelCatalog();
	if (catalog.isPending) return <Loading />;
	if (catalog.error) return <ErrorAlert error={catalog.error} />;
	const key = (c: CatalogModel) => `${c.graph}/${c.model.name}`;
	const suggested = (c: CatalogModel) => {
		const hit = why
			? Object.keys(why).find((t) => t.startsWith(`${c.model.name}.`))
			: undefined;
		return hit ? why?.[hit] : undefined;
	};
	return (
		<ChoiceList
			empty="None of your Graphs has a model yet."
			choices={catalog.models.map((c) => ({
				id: key(c),
				label: modelLabel(c.graph, c.model.name),
				hint: `${c.model.node_types + c.model.edge_types} ${c.model.node_types + c.model.edge_types === 1 ? "type" : "types"}`,
				why: suggested(c),
				checked: covers(value, c),
			}))}
			onToggle={
				onChange &&
				((id, on) => {
					const c = catalog.models.find((m) => key(m) === id);
					if (c) onChange(toggleModel(value, c, on));
				})
			}
		/>
	);
}

/** Per covered model, its fields and their levels; targets that name no covered model below them. */
export function ModelsEditor({ value, onChange, why, people }: EditorProps) {
	const loose = value.fields.filter(
		(f) =>
			!value.models.some(
				(m) => m.graph === f.graph && f.target.startsWith(`${m.model}.`),
			),
	);
	return (
		<div className="flex flex-col gap-4">
			{value.models.map((m) => (
				<ModelSection
					key={`${m.graph}-${m.model}`}
					graph={m.graph}
					model={m.model}
					value={value}
					onChange={onChange}
					why={why}
					people={people}
				/>
			))}
			{loose.length > 0 && (
				<PanelBox title="Across models" flush>
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>Graph</TableHead>
								<TableHead>Target</TableHead>
								<TableHead>Level</TableHead>
								<TableHead className="w-10" />
							</TableRow>
						</TableHeader>
						<TableBody>
							{loose.map((f) => (
								<FieldRow
									key={`${f.graph}-${f.target}`}
									graph={f.graph}
									target={f.target}
									label={<span className="font-mono">{f.target}</span>}
									lead={f.graph}
									value={value}
									onChange={onChange}
									why={why}
								/>
							))}
						</TableBody>
					</Table>
				</PanelBox>
			)}
		</div>
	);
}

/** What the Graph's people rules hold back in one model, whatever the policy says: "people can't see …". */
function PeopleNote({
	graph,
	prefix,
	people = [],
}: {
	graph: string;
	prefix: string;
	people?: Policy["people"];
}) {
	const mine = people.filter(
		(p) => p.graph === graph && p.target.startsWith(prefix),
	);
	const named = (level: Level) =>
		mine
			.filter((p) => p.level === level)
			.map((p) => p.target.slice(prefix.length));
	const hidden = named("hidden");
	const masked = named("masked");
	if (!hidden.length && !masked.length) return null;
	return (
		<p className="px-3 py-2 text-muted-foreground text-sm">
			{hidden.length > 0 &&
				`Hidden · people can't see it: ${hidden.join(", ")}`}
			{hidden.length > 0 && masked.length > 0 && " · "}
			{masked.length > 0 && `Masked · people see •••: ${masked.join(", ")}`}
		</p>
	);
}

function setLevel(
	value: PolicyIn,
	graph: string,
	target: string,
	level: Level | null,
): PolicyIn {
	const rest = value.fields.filter(
		(f) => !(f.graph === graph && f.target === target),
	);
	const at = value.fields.findIndex(
		(f) => f.graph === graph && f.target === target,
	);
	if (level === null) return { ...value, fields: rest };
	const row = { graph, target, level };
	const fields = [...value.fields];
	if (at === -1) fields.push(row);
	else fields[at] = row;
	return { ...value, fields };
}

function FieldRow({
	graph,
	target,
	lead,
	label,
	kind,
	value,
	onChange,
	why,
}: EditorProps & {
	graph: string;
	target: string;
	lead: React.ReactNode;
	label: React.ReactNode;
	kind?: string;
}) {
	const level =
		value.fields.find((f) => f.graph === graph && f.target === target)?.level ??
		null;
	return (
		<TableRow>
			<TableCell className="text-muted-foreground">{lead}</TableCell>
			<TableCell>{label}</TableCell>
			{kind !== undefined && (
				<TableCell className="font-mono text-muted-foreground">
					{kind}
				</TableCell>
			)}
			<TableCell>
				<AccessLevelPicker
					ladder="fields"
					size="xs"
					value={level}
					readOnly={!onChange}
					aria-label={`Level of ${target}`}
					onValueChange={(next) =>
						onChange?.(setLevel(value, graph, target, next as Level))
					}
				/>
			</TableCell>
			<TableCell className="text-right">
				<span className="flex items-center justify-end gap-1">
					<Suggested why={why?.[target]} />
					{onChange && (
						<Button
							size="icon-xs"
							variant="ghost"
							aria-label={`Drop ${target}: it takes the model's level`}
							onClick={() => onChange(setLevel(value, graph, target, null))}
						>
							<X />
						</Button>
					)}
				</span>
			</TableCell>
		</TableRow>
	);
}

function ModelSection({
	graph,
	model,
	value,
	onChange,
	why,
	people,
}: EditorProps & { graph: string; model: string }) {
	const info = useModel(graph, model);
	const content = info.data?.active_version ?? null;
	const types = content ? [...content.node_types, ...content.edge_types] : [];
	const kinds = new Map(
		types.flatMap((t) =>
			t.properties.map((p) => [`${t.name}.${p.name}`, p.range] as const),
		),
	);
	const prefix = `${model}.`;
	const own = value.models.find((m) => m.graph === graph && m.model === model);
	const rows = value.fields.filter(
		(f) => f.graph === graph && f.target.startsWith(prefix),
	);
	const byType = new Map<string, typeof rows>();
	for (const f of rows) {
		const type = f.target.slice(prefix.length).split(".")[0] ?? "";
		byType.set(type, [...(byType.get(type) ?? []), f]);
	}
	const listed = new Set(rows.map((f) => f.target));
	const addable = [...kinds.keys()].filter((k) => !listed.has(prefix + k));
	const nodeTypes = content?.node_types ?? [];
	const shown = [
		...nodeTypes.map((t) => t.name),
		...[...byType.keys()].filter((t) => !nodeTypes.some((n) => n.name === t)),
	];
	const fallback = own?.default_level ?? "metadata_only";

	return (
		<StepPanel
			title={modelLabel(graph, model)}
			aside={
				<span className="flex flex-wrap items-center gap-2 text-sm">
					<span className="text-muted-foreground">Fields not listed are</span>
					<AccessLevelPicker
						ladder="fields"
						size="xs"
						value={fallback}
						readOnly={!onChange}
						aria-label={`Level of ${model}'s fields not listed`}
						onValueChange={(next) =>
							onChange?.({
								...value,
								models: value.models.map((m) =>
									m === own ? { ...m, default_level: next as Level } : m,
								),
							})
						}
					/>
					{onChange && addable.length > 0 && (
						<Select
							value=""
							onValueChange={(k) =>
								onChange(setLevel(value, graph, prefix + k, fallback))
							}
						>
							<SelectTrigger
								aria-label={`Add a field of ${model}`}
								className="w-48"
							>
								<SelectValue placeholder="+ Add a field" />
							</SelectTrigger>
							<SelectContent>
								{addable.map((k) => (
									<SelectItem key={k} value={k}>
										{k}
									</SelectItem>
								))}
							</SelectContent>
						</Select>
					)}
				</span>
			}
		>
			<PeopleNote graph={graph} prefix={prefix} people={people} />
			{info.isPending ? (
				<Loading />
			) : info.isError ? (
				<ErrorAlert error={info.error} />
			) : !content ? (
				<p className="text-muted-foreground text-sm">
					{model} has no published version, so it has no fields to list.
				</p>
			) : (
				<div className="overflow-x-auto border">
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>Type</TableHead>
								<TableHead>Field</TableHead>
								<TableHead>Kind</TableHead>
								<TableHead>Level</TableHead>
								<TableHead>Which records</TableHead>
							</TableRow>
						</TableHeader>
						<TableBody>
							{shown.map((type) => {
								const fields = byType.get(type) ?? [];
								const node = nodeTypes.find((t) => t.name === type);
								return (
									<Fragment key={type}>
										<TableRow>
											<TableCell className="align-top font-mono font-semibold">
												{type}
											</TableCell>
											<TableCell colSpan={3} />
											<TableCell>
												{node ? (
													<WhichRecords
														graph={graph}
														type={prefix + type}
														properties={node.properties}
														value={value}
														onChange={onChange}
													/>
												) : (
													<span className="text-muted-foreground text-sm">
														an edge type: Which records is set on node types
													</span>
												)}
											</TableCell>
										</TableRow>
										{fields.map((f) => {
											const field = f.target.slice(
												prefix.length + type.length + 1,
											);
											return (
												<FieldRow
													key={f.target}
													graph={graph}
													target={f.target}
													lead=""
													label={
														field ? (
															<span className="font-mono">{field}</span>
														) : (
															<span className="text-muted-foreground">
																every field
															</span>
														)
													}
													kind={kinds.get(`${type}.${field}`) ?? ""}
													value={value}
													onChange={onChange}
													why={why}
												/>
											);
										})}
									</Fragment>
								);
							})}
						</TableBody>
					</Table>
				</div>
			)}
		</StepPanel>
	);
}

/** One record of each covered model, as a tool call would carry it: the policy page's right column. */
export function RecordPreviews({ value }: { value: PolicyIn }) {
	return (
		<>
			{value.models.map((m) => (
				<ModelPreview
					key={`${m.graph}-${m.model}`}
					graph={m.graph}
					model={m.model}
					value={value}
				/>
			))}
		</>
	);
}

function ModelPreview({
	graph,
	model,
	value,
}: {
	graph: string;
	model: string;
	value: PolicyIn;
}) {
	const info = useModel(graph, model);
	const nodeTypes = info.data?.active_version?.node_types ?? [];
	if (nodeTypes.length === 0) return null;
	return (
		<RecordPreview
			value={value}
			types={nodeTypes.map((t) => ({ graph, type: `${model}.${t.name}` }))}
		/>
	);
}

/** One covered model as New policy's first step edits it: the level of fields not listed, + Add a field, and a
 * flat table of the fields listed. Which records and the record preview are on the policy's Models tab. */
export function ModelFieldsPanel({
	graph,
	model,
	value,
	onChange,
	why,
}: EditorProps & { graph: string; model: string }) {
	const info = useModel(graph, model);
	const content = info.data?.active_version ?? null;
	const types = content ? [...content.node_types, ...content.edge_types] : [];
	const kinds = new Map(
		types.flatMap((t) =>
			t.properties.map((p) => [`${t.name}.${p.name}`, p.range] as const),
		),
	);
	const prefix = `${model}.`;
	const own = value.models.find((m) => m.graph === graph && m.model === model);
	const rows = value.fields.filter(
		(f) => f.graph === graph && f.target.startsWith(prefix),
	);
	const listed = new Set(rows.map((f) => f.target));
	const addable = [...kinds.keys()].filter((k) => !listed.has(prefix + k));
	const fallback = own?.default_level ?? "metadata_only";
	return (
		<StepPanel
			title={`2 · What it sees in ${model}`}
			aside={
				<span className="flex items-center gap-2 text-sm">
					<span className="text-muted-foreground">Fields not listed are</span>
					<AccessLevelPicker
						ladder="fields"
						size="xs"
						value={fallback}
						readOnly={!onChange}
						aria-label={`Level of ${model}'s fields not listed`}
						onValueChange={(next) =>
							onChange?.({
								...value,
								models: value.models.map((m) =>
									m === own ? { ...m, default_level: next as Level } : m,
								),
							})
						}
					/>
				</span>
			}
		>
			{onChange && addable.length > 0 && (
				<Select
					value=""
					onValueChange={(k) =>
						onChange(setLevel(value, graph, prefix + k, fallback))
					}
				>
					<SelectTrigger
						aria-label={`Add a field of ${model}`}
						className="w-56"
					>
						<SelectValue placeholder="+ Add a field" />
					</SelectTrigger>
					<SelectContent>
						{addable.map((k) => (
							<SelectItem key={k} value={k}>
								{k}
							</SelectItem>
						))}
					</SelectContent>
				</Select>
			)}
			{info.isPending ? (
				<Loading />
			) : info.isError ? (
				<ErrorAlert error={info.error} />
			) : !content ? (
				<p className="text-muted-foreground text-sm">
					{model} has no published version, so it has no fields to list.
				</p>
			) : (
				<div className="overflow-x-auto border">
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>Type</TableHead>
								<TableHead>Field</TableHead>
								<TableHead>Kind</TableHead>
								<TableHead>Level</TableHead>
								<TableHead className="w-24" />
							</TableRow>
						</TableHeader>
						<TableBody>
							{rows.map((f) => {
								const [type = "", field = ""] = f.target
									.slice(prefix.length)
									.split(".");
								return (
									<FieldRow
										key={f.target}
										graph={graph}
										target={f.target}
										lead={
											<span className="font-mono text-foreground">{type}</span>
										}
										label={
											field ? (
												<span className="font-mono">{field}</span>
											) : (
												<span className="text-muted-foreground">
													every field
												</span>
											)
										}
										kind={kinds.get(`${type}.${field}`) ?? ""}
										value={value}
										onChange={onChange}
										why={why}
									/>
								);
							})}
							{rows.length === 0 && (
								<TableRow>
									<TableCell colSpan={5} className="text-muted-foreground">
										No field listed: every field is at the level above.
									</TableCell>
								</TableRow>
							)}
						</TableBody>
					</Table>
				</div>
			)}
		</StepPanel>
	);
}
