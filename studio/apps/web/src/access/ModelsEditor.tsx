/**
 * What a policy lets through of the person's models, field by field, on the fields ladder (Sealed · Hidden ·
 * Metadata only · Masked · Readable). The policy's Models tab and the New policy wizard's first step both edit with
 * it. The owner sees every value; a policy limits agents, LLMs and tools.
 *
 * | Piece | Edits |
 * |---|---|
 * | `LadderLegend` | nothing: the ladder's rungs and what each lets through |
 * | `ModelChoices` | which models the policy covers, from every Graph; a model not picked is Hidden |
 * | `ModelsEditor` | per covered model, the level of fields not listed, and each listed field's level (a field, or a tag of the Graph); a Sealed field its type's Which records filters on is flagged |
 * | `SealedNote` | each Which records filter on a Sealed field, with Make it Hidden and Remove the filter; the policy cannot be saved while one is left |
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
	ACCESS_LADDERS,
	type AccessLadder,
	AccessLevelPicker,
	Alert,
	AlertDescription,
	AlertTitle,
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
import { TriangleAlert, X } from "lucide-react";
import { Fragment } from "react";
import { ErrorAlert, Loading } from "@/app/states";
import { useModel, useTags } from "@/model/queries";

/** A field target naming a tag: `tag:commercial` reaches every field tagged `commercial`. */
const TAG = "tag:";

import {
	AddMenu,
	ChoiceList,
	LevelMenu,
	modelLabel,
	StepPanel,
	Suggested,
	SWATCH,
} from "./parts";
import {
	type CatalogModel,
	type Level,
	type PolicyIn,
	type SealedFilter,
	useModelCatalog,
	useSealedFilters,
} from "./queries";
import { RecordPreview, WhichRecords, withoutFilter } from "./WhichRecords";

/** What each rung lets an LLM or a tool have. */
const RUNG_SAYS: Record<string, string> = {
	sealed: "not sent, and its reads never use it",
	hidden: "not sent, not even its name",
	metadata_only: "its name and kind, never a value",
	masked: "LLMs and tools get a stand-in",
	readable: "the real value",
	none: "not listed or opened",
	read: "list and open",
	read_write: "also create, change and delete",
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
			{ladder === "fields" && (
				<span className="text-muted-foreground">
					· you see every value; a policy limits agents, LLMs and tools
				</span>
			)}
		</div>
	);
}

interface EditorProps {
	value: PolicyIn;
	/** Left out: read-only. */
	onChange?: (next: PolicyIn) => void;
	/** A drafted row's target → the words it came from. */
	why?: Record<string, string>;
}

const covers = (value: PolicyIn, c: CatalogModel) =>
	value.models.some((m) => m.graph === c.graph && m.model === c.model.name);

/** Add or drop a model; a dropped model's fields go with it. A model added starts at Metadata only. */
/** `value` covering `model` of `graph`, at Metadata only for every field; unchanged when it already does. */
function withModel(value: PolicyIn, graph: string, model: string): PolicyIn {
	if (value.models.some((m) => m.graph === graph && m.model === model))
		return value;
	return {
		...value,
		models: [...value.models, { graph, model, default_level: "metadata_only" }],
	};
}

function toggleModel(value: PolicyIn, c: CatalogModel, on: boolean): PolicyIn {
	if (on) return withModel(value, c.graph, c.model.name);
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
				hint: `${c.model.node_types + c.model.edge_types} ${c.model.node_types + c.model.edge_types === 1 ? "type" : "types"} · ${c.model.fields} ${c.model.fields === 1 ? "field" : "fields"}`,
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
export function ModelsEditor({ value, onChange, why }: EditorProps) {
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

/** `Fields not listed are [Metadata only ▾]  + Add a field`: the model's own level and a field to list. */
function NotListed({
	model,
	fallback,
	addable,
	onLevel,
	onAdd,
}: {
	model: string;
	fallback: Level;
	addable: string[];
	/** Left out: read-only. */
	onLevel?: (level: Level) => void;
	onAdd?: (field: string) => void;
}) {
	return (
		<span className="flex flex-wrap items-center gap-2 text-sm">
			<span className="text-muted-foreground">Fields not listed are</span>
			<LevelMenu
				ladder="fields"
				value={fallback}
				label={`Level of ${model}'s fields not listed`}
				onChange={onLevel && ((next) => onLevel(next as Level))}
			/>
			{onAdd && addable.length > 0 && (
				<AddMenu label="Add a field" items={addable} onAdd={onAdd} />
			)}
		</span>
	);
}

/**
 * What **Add a field** offers one model: its fields not yet listed, then the Graph's tags not yet listed (a tag
 * reaches every field it is on, in every model of the Graph); `targetOf` turns a pick into its target.
 */
function useAddable(
	graph: string,
	prefix: string,
	fields: string[],
	value: PolicyIn,
) {
	const tags = useTags(graph).data ?? [];
	const listed = new Set(
		value.fields.filter((f) => f.graph === graph).map((f) => f.target),
	);
	return {
		addable: [
			...fields.filter((k) => !listed.has(prefix + k)),
			...tags.map((t) => `${TAG}${t.tag}`).filter((t) => !listed.has(t)),
		],
		targetOf: (k: string) => (k.startsWith(TAG) ? k : prefix + k),
	};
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
	const sealedBy = useSealedFilters(value).data ?? [];
	const filtered =
		level === "sealed"
			? sealedBy.find((s) => s.graph === graph && s.target === target)
			: undefined;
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
				{filtered && (
					<div className="mt-1 text-warning text-xs">
						Which records filters on {filtered.property}
					</div>
				)}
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
	// A tag picked here is listed under Across models.
	const { addable, targetOf } = useAddable(
		graph,
		prefix,
		[...kinds.keys()],
		value,
	);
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
				<NotListed
					model={model}
					fallback={fallback}
					addable={addable}
					onLevel={
						onChange &&
						((next) =>
							onChange({
								...value,
								models: value.models.map((m) =>
									m === own ? { ...m, default_level: next } : m,
								),
							}))
					}
					onAdd={
						onChange &&
						((k) => onChange(setLevel(value, graph, targetOf(k), fallback)))
					}
				/>
			}
		>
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

/** Each Which records filter on a field the policy seals, and the two ways out; nothing when there is none. */
export function SealedNote({
	value,
	onChange,
}: {
	value: PolicyIn;
	onChange?: (next: PolicyIn) => void;
}) {
	const clashes = useSealedFilters(value).data ?? [];
	if (clashes.length === 0) return null;
	const hide = (s: SealedFilter) =>
		onChange?.(setLevel(value, s.graph, `${s.type}.${s.property}`, "hidden"));
	return (
		<>
			{clashes.map((s) => {
				const type = s.type.split(".").pop();
				return (
					<Alert key={`${s.graph}-${s.type}-${s.property}`} tone="warning">
						<TriangleAlert aria-hidden />
						<AlertTitle>Sealed, and Which records filters on it.</AlertTitle>
						<AlertDescription className="flex flex-col gap-2">
							<span>
								{type} records are kept by a filter on{" "}
								<code className="font-mono">{s.property}</code>, and Sealed
								means no read of this policy may filter on it: every {type} read
								would be refused <code className="font-mono">access.field</code>
								. Make it Hidden to keep the filter, or remove the filter to
								seal it.
							</span>
							{onChange && (
								<span className="flex gap-2">
									<Button size="sm" variant="outline" onClick={() => hide(s)}>
										Make it Hidden
									</Button>
									<Button
										size="sm"
										variant="ghost"
										onClick={() => onChange(withoutFilter(value, s))}
									>
										Remove the filter
									</Button>
								</span>
							)}
						</AlertDescription>
					</Alert>
				);
			})}
		</>
	);
}

/** One record of each covered model, as a tool call would carry it: the policy page's right column. */
export function RecordPreviews({
	value,
	agent,
}: {
	value: PolicyIn;
	/** An agent the policy is the job of. */
	agent?: string;
}) {
	return (
		<>
			{value.models.map((m) => (
				<ModelPreview
					key={`${m.graph}-${m.model}`}
					graph={m.graph}
					model={m.model}
					value={value}
					agent={agent}
				/>
			))}
		</>
	);
}

function ModelPreview({
	graph,
	model,
	value,
	agent,
}: {
	graph: string;
	model: string;
	value: PolicyIn;
	agent?: string;
}) {
	const info = useModel(graph, model);
	const nodeTypes = info.data?.active_version?.node_types ?? [];
	if (nodeTypes.length === 0) return null;
	return (
		<RecordPreview
			value={value}
			agent={agent}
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
	foot,
}: EditorProps & {
	graph: string;
	model: string;
	/** A muted line at the panel's foot. */
	foot?: React.ReactNode;
}) {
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
	// A tag row is listed here too: the wizard has no Across models.
	const rows = value.fields.filter(
		(f) =>
			f.graph === graph &&
			(f.target.startsWith(prefix) || f.target.startsWith(TAG)),
	);
	const { addable, targetOf } = useAddable(
		graph,
		prefix,
		[...kinds.keys()],
		value,
	);
	const fallback = own?.default_level ?? "metadata_only";
	return (
		<StepPanel
			title={`2 · What it sees in ${model}`}
			aside={
				<NotListed
					model={model}
					fallback={fallback}
					addable={addable}
					onLevel={
						onChange &&
						((next) =>
							onChange({
								...value,
								models: value.models.map((m) =>
									m === own ? { ...m, default_level: next } : m,
								),
							}))
					}
					onAdd={
						onChange &&
						((k) => onChange(setLevel(value, graph, targetOf(k), fallback)))
					}
				/>
			}
		>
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
								if (f.target.startsWith(TAG))
									return (
										<FieldRow
											key={f.target}
											graph={graph}
											target={f.target}
											lead=""
											label={<span className="font-mono">{f.target}</span>}
											kind="tag"
											value={value}
											onChange={onChange}
											why={why}
										/>
									);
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
			{foot}
		</StepPanel>
	);
}
