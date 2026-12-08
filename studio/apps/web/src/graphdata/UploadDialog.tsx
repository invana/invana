/**
 * Upload: rows into one type of a model, in four steps — Source, Into a type,
 * Columns, Preview — then Write. The source is a file, or a dataset of one of
 * the caller's connections that reads as datasets (a SQL table or view, a file
 * in S3). It goes to the engine when the type is picked, as a draft load with
 * a mapping suggested by column name; each change to a column is saved to the
 * draft; Preview checks every row, nothing written; Write runs it and opens the
 * load. Close before Write discards the draft. Nothing in a source changes.
 *
 * Opened from a type's records, the type is already picked; `from="dataset"`
 * opens on a connection's dataset.
 */

import {
	type FieldValues,
	Form,
	FormField,
	Label,
	RadioGroup,
	RadioGroupItem,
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
	MetricGrid,
	MetricTile,
	StageTrail,
	type StageTrailStep,
	StatusDot,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { ProblemAlert } from "@/app/ProblemAlert";
import { useConnections, useDatasets } from "@/connections/queries";
import { modelPaths } from "@/model/paths";
import { useModel, useModels } from "@/model/queries";
import { useSettingsRoute } from "@/settings/route";
import { shown } from "./format";
import { LoadWarnings } from "./LoadWarnings";
import {
	discardLoad,
	type LoadPreview,
	type LoadView,
	type Mapping,
	useLoadFromDataset,
	useMapLoad,
	usePreviewLoad,
	useRunLoad,
	useUpload,
} from "./queries";

type Step = "source" | "into" | "columns" | "preview";
const STEPS: { id: Step; label: string }[] = [
	{ id: "source", label: "1 · Source" },
	{ id: "into", label: "2 · Into a type" },
	{ id: "columns", label: "3 · Columns" },
	{ id: "preview", label: "4 · Preview" },
];
const NOT_LOADED = "__none__";
const MAX_BYTES = 500_000_000;
/** The connector categories read as datasets. */
const DATASET_CATEGORIES = ["sql-database", "document-database", "files"];
type Way = "file" | "dataset";

function trail(at: Step): StageTrailStep[] {
	const index = STEPS.findIndex((s) => s.id === at);
	return STEPS.map((s, i) => ({
		id: s.id,
		label: s.label,
		state: i < index ? "done" : i === index ? "current" : "todo",
	}));
}

export function UploadDialog({
	graph,
	into,
	from = "file",
	onClose,
}: {
	graph: string;
	/** The type to load into; left out, Upload asks for it. */
	into?: { model: string; type: string };
	/** Which source it opens on. */
	from?: Way;
	onClose: () => void;
}) {
	const navigate = useNavigate();
	const settings = useSettingsRoute();
	const [step, setStep] = useState<Step>("source");
	const [way, setWay] = useState<Way>(from);
	const [file, setFile] = useState<File | null>(null);
	const [dataset, setDataset] = useState({ connection: "", dataset: "" });
	const sources = (useConnections().data ?? []).filter((c) =>
		DATASET_CATEGORIES.includes(c.category ?? ""),
	);
	const sourceId = sources.find((c) => c.name === dataset.connection)?.id ?? "";
	const datasets = useDatasets(sourceId, way === "dataset" && sourceId !== "");
	const ready =
		way === "file"
			? file !== null
			: dataset.connection !== "" && dataset.dataset !== "";
	const [target, setTarget] = useState(into ?? { model: "", type: "" });
	const [load, setLoad] = useState<LoadView | null>(null);
	const [preview, setPreview] = useState<LoadPreview | null>(null);
	const models = useModels(graph).data ?? [];
	const model = useModel(graph, target.model).data;
	const version = model?.active_version;
	const types = [
		...(version?.node_types ?? []),
		...(version?.edge_types ?? []),
	];
	const shape = types.find((t) => t.name === target.type);
	const isEdge = !!version?.edge_types.some((t) => t.name === target.type);
	const upload = useUpload(graph);
	const fromDataset = useLoadFromDataset(graph);
	const remap = useMapLoad(graph);
	const check = usePreviewLoad(graph);
	const run = useRunLoad(graph);
	const error =
		upload.error ??
		fromDataset.error ??
		remap.error ??
		check.error ??
		run.error ??
		datasets.error;

	/** Map again: the same source read afresh against the model's active version. */
	const mapAgain = () => {
		for (const m of [remap, check, run]) m.reset();
		setPreview(null);
		send();
	};
	/** Map a column: back to the columns, with the refusal cleared. */
	const mapColumn = () => {
		for (const m of [remap, check, run]) m.reset();
		setStep("columns");
	};

	const close = () => {
		if (load && load.state === "draft") void discardLoad(graph, load.id);
		onClose();
	};
	const made = {
		onSuccess: (draft: LoadView) => {
			setLoad(draft);
			setStep("columns");
		},
	};
	const send = (to = target, picked = file) => {
		if (way === "file" && picked) upload.mutate({ file: picked, ...to }, made);
		if (way === "dataset") fromDataset.mutate({ ...to, source: dataset }, made);
	};
	const sending = upload.isPending || fromDataset.isPending;
	const save = (mapping: Mapping) => {
		if (!load) return;
		setPreview(null);
		remap.mutate({ id: load.id, mapping }, { onSuccess: setLoad });
	};
	const setColumn = (column: string, property: string) =>
		load &&
		save({
			...load.mapping,
			columns: { ...load.mapping.columns, [column]: property || null },
		});
	const setEnd = (end: "source" | "target", column: string) =>
		load && save({ ...load.mapping, [end]: column || null });

	const properties = [
		{ value: NOT_LOADED, label: "Not loaded" },
		...(shape?.properties ?? []).map((p) => ({
			value: p.name,
			label: p.key ? `${p.name} · key` : p.name,
			description: p.range,
		})),
	];
	const columns = load?.columns ?? [];
	const endColumns = [
		{ value: NOT_LOADED, label: "None" },
		...columns.map((c) => ({ value: c, label: c })),
	];

	const form = useForm<FieldValues>({
		defaultValues: {
			upload: { file: [] },
			dataset: { connection: "", dataset: "" },
			into: { model: target.model, type: target.type },
			ends: { source: NOT_LOADED, target: NOT_LOADED },
			cols: {},
		},
	});
	// What the engine holds for the load is what the selects show; a reset in code does not save.
	useEffect(() => {
		form.reset({
			upload: { file: [] },
			dataset: form.getValues("dataset"),
			into: { model: target.model, type: target.type },
			ends: {
				source: load?.mapping.source ?? NOT_LOADED,
				target: load?.mapping.target ?? NOT_LOADED,
			},
			cols: Object.fromEntries(
				(load?.columns ?? []).map((c, i) => [
					`c${i}`,
					load?.mapping.columns[c] ?? NOT_LOADED,
				]),
			),
		});
	}, [load, target.model, target.type, form]);
	const pick = (v: unknown) => (v === NOT_LOADED ? "" : String(v));
	const choices = (
		rows: { value: string; label: string; description?: string }[],
	) =>
		rows.map((r) => ({
			label: r.label,
			value: r.value,
			description: r.description,
		}));

	return (
		<Dialog open onOpenChange={(open) => !open && close()}>
			<DialogContent className="gap-4 sm:max-w-4xl">
				<Form {...form}>
					<DialogHeader>
						<DialogTitle>
							Upload
							{target.type ? ` into ${target.model} › ${target.type}` : ""}
						</DialogTitle>
						<DialogDescription>
							{way === "file" && file
								? `${file.name} · ${(file.size / 1024).toFixed(0)} KB${load ? ` · ${load.columns.length} columns` : ""}`
								: way === "dataset" && dataset.dataset
									? `${dataset.connection} · ${dataset.dataset}${load ? ` · ${load.columns.length} columns` : ""}`
									: "A file, or a connection's dataset; every row is checked against the model before anything is written."}
						</DialogDescription>
					</DialogHeader>
					<StageTrail steps={trail(step)} aria-label="Steps" />

					<DialogBody>
						{step === "source" && (
							<div className="flex flex-col gap-3">
								<RadioGroup
									value={way}
									onValueChange={(v) => setWay(v as Way)}
									aria-label="Source"
									className="flex flex-col gap-2"
								>
									<Label className="flex items-center gap-2 font-normal">
										<RadioGroupItem value="file" />
										<span>
											<b>A file</b>{" "}
											<span className="text-muted-foreground">
												CSV, JSON or JSON Lines, kept in your storage
											</span>
										</span>
									</Label>
									<Label className="flex items-center gap-2 font-normal">
										<RadioGroupItem
											value="dataset"
											disabled={sources.length === 0}
										/>
										<span>
											<b>A connection's dataset</b>{" "}
											<span className="text-muted-foreground">
												a SQL table or view, or a file in S3; read as you,
												nothing in it changes
											</span>
										</span>
									</Label>
								</RadioGroup>
								{sources.length === 0 && (
									<p className="text-muted-foreground text-sm">
										None of your connections serves datasets. A PostgreSQL,
										TimescaleDB or S3 connection does.{" "}
										<Button
											variant="link"
											size="sm"
											className="h-auto px-0"
											onClick={() => {
												close();
												settings.go("connections");
											}}
										>
											Add a connection in Settings
										</Button>
									</p>
								)}
								{way === "file" && (
									<FormField.ObjectField
										control={form.control}
										name="upload"
										fields={[
											{
												name: "file",
												type: "file",
												label: "File",
												accept: ".csv,.json,.jsonl",
												maxBytes: MAX_BYTES,
												description:
													"Drop a CSV, JSON or JSON Lines file here, or click to pick one",
												colSpan: 2,
											},
										]}
										labelPosition="top"
										columns={2}
										onFieldChange={(_name, files) => {
											const [picked] = files as File[];
											if (!picked) return;
											setFile(picked);
											if (into) send(into, picked);
											else setStep("into");
										}}
									/>
								)}
								{way === "dataset" && sources.length > 0 && (
									<FormField.ObjectField
										control={form.control}
										name="dataset"
										fields={[
											{
												name: "connection",
												type: "select",
												label: "Connection",
												placeholder: "Pick a connection",
												options: sources.map((c) => ({
													label: c.name,
													value: c.name,
													description: c.kind,
												})),
											},
											{
												name: "dataset",
												type: "select",
												label: "Dataset",
												placeholder: datasets.isFetching
													? "Reading its datasets…"
													: "Pick a dataset",
												options: (datasets.data ?? []).map((d) => ({
													label: d.name,
													value: d.name,
													description:
														d.count === null
															? d.kind
															: `${d.kind} · ${d.count.toLocaleString()} rows`,
												})),
											},
										]}
										labelPosition="top"
										columns={2}
										onFieldChange={(name, v) => {
											if (name === "connection") {
												setDataset({ connection: String(v), dataset: "" });
												form.setValue("dataset.dataset", "");
											} else setDataset({ ...dataset, dataset: String(v) });
										}}
									/>
								)}
							</div>
						)}

						{step === "into" && (
							<FormField.ObjectField
								control={form.control}
								name="into"
								fields={[
									{
										name: "model",
										type: "select",
										label: "Model",
										placeholder: "Pick a model",
										options: models
											.filter((m) => m.active)
											.map((m) => ({ label: m.name, value: m.name })),
									},
									{
										name: "type",
										type: "select",
										label: "Type",
										placeholder: "Pick a type",
										options: types.map((t) => ({
											label: t.name,
											value: t.name,
										})),
									},
								]}
								labelPosition="top"
								columns={2}
								onFieldChange={(name, v) => {
									if (name === "model") {
										setTarget({ model: String(v), type: "" });
										form.setValue("into.type", "");
									} else setTarget({ ...target, type: String(v) });
								}}
							/>
						)}

						{step === "columns" && load && (
							<div className="flex flex-col gap-3">
								<LoadWarnings warnings={load.warnings} />
								{isEdge && (
									<>
										<p className="text-sm">
											Each row joins the record whose key is in the source
											column, to the one in the target column.
										</p>
										<FormField.ObjectField
											control={form.control}
											name="ends"
											fields={[
												{
													name: "source",
													type: "select",
													label: "The source's key column",
													options: choices(endColumns),
												},
												{
													name: "target",
													type: "select",
													label: "The target's key column",
													options: choices(endColumns),
												},
											]}
											labelPosition="top"
											columns={2}
											onFieldChange={(name, v) =>
												setEnd(name as "source" | "target", pick(v))
											}
										/>
									</>
								)}
								<div className="border">
									<Table>
										<TableHeader>
											<TableRow>
												<TableHead>
													{way === "file"
														? "Column in the file"
														: "Column in the dataset"}
												</TableHead>
												<TableHead>Property</TableHead>
											</TableRow>
										</TableHeader>
										<TableBody>
											{columns.map((c) => {
												const point = Object.entries(load.mapping.points).find(
													([, pair]) => pair.includes(c),
												);
												const end =
													c === load.mapping.source ||
													c === load.mapping.target;
												return (
													<TableRow key={c}>
														<TableCell className="font-mono">{c}</TableCell>
														<TableCell>
															{point || end ? (
																<span className="text-muted-foreground">
																	{point
																		? `${point[0]} (${point[1][0] === c ? "lat" : "lon"})`
																		: c === load.mapping.source
																			? "the source's key"
																			: "the target's key"}
																</span>
															) : (
																<FormField.ObjectField
																	control={form.control}
																	name="cols"
																	fields={[
																		{
																			name: `c${columns.indexOf(c)}`,
																			type: "select",
																			label: `Property for ${c}`,
																			hideLabel: true,
																			options: choices(properties),
																		},
																	]}
																	labelPosition="top"
																	columns={1}
																	onFieldChange={(_name, v) =>
																		setColumn(c, pick(v))
																	}
																/>
															)}
														</TableCell>
													</TableRow>
												);
											})}
										</TableBody>
									</Table>
								</div>
							</div>
						)}

						{step === "preview" && preview && (
							<div className="flex flex-col gap-3">
								<MetricGrid columns={4}>
									<MetricTile
										label="To create"
										value={preview.created.toLocaleString()}
									/>
									<MetricTile
										label="To update"
										value={preview.updated.toLocaleString()}
										caption={`${preview.values_changed.toLocaleString()} values`}
									/>
									<MetricTile
										label="Unchanged"
										value={preview.unchanged.toLocaleString()}
									/>
									<MetricTile
										label="Refused"
										value={preview.refused.toLocaleString()}
										tone={preview.refused ? "warning" : undefined}
										flagged={preview.refused > 0}
									/>
								</MetricGrid>
								<div className="border">
									<Table>
										<TableHeader>
											<TableRow>
												<TableHead>Column</TableHead>
												<TableHead>Property</TableHead>
												<TableHead>First value</TableHead>
												<TableHead>Fits</TableHead>
											</TableRow>
										</TableHeader>
										<TableBody>
											{preview.columns.map((c) => {
												const refused = Object.keys(c.refused).length > 0;
												return (
													<TableRow key={c.column}>
														<TableCell className="font-mono">
															{c.column}
														</TableCell>
														<TableCell
															className={
																c.property ? "" : "text-muted-foreground"
															}
														>
															{c.property ?? "Not loaded"}
															{c.range ? ` · ${c.range}` : ""}
														</TableCell>
														<TableCell className="font-mono">
															{shown(c.sample[0])}
														</TableCell>
														<TableCell>
															<span className="inline-flex items-center gap-1.5">
																<StatusDot
																	tone={refused ? "warning" : "success"}
																	size="xs"
																/>
																{refused
																	? Object.entries(c.refused)
																			.map(([code, n]) => `${n} ${code}`)
																			.join(", ")
																	: `${c.fits.toLocaleString()} rows`}
															</span>
														</TableCell>
													</TableRow>
												);
											})}
										</TableBody>
									</Table>
								</div>
								{preview.refusals.length > 0 && (
									<div className="border">
										<Table>
											<TableHeader>
												<TableRow>
													<TableHead>Row</TableHead>
													<TableHead>Key</TableHead>
													<TableHead>Why it is refused</TableHead>
												</TableRow>
											</TableHeader>
											<TableBody>
												{preview.refusals.slice(0, 20).map((r) => (
													<TableRow
														key={`${r.row}:${r.code}:${r.property ?? ""}`}
													>
														<TableCell className="font-mono">
															{r.row.toLocaleString()}
														</TableCell>
														<TableCell className="font-mono">
															{r.record_key ?? "—"}
														</TableCell>
														<TableCell>{r.message}</TableCell>
													</TableRow>
												))}
											</TableBody>
										</Table>
									</div>
								)}
							</div>
						)}
					</DialogBody>

					{error && (
						<ProblemAlert
							error={error}
							fixes={{
								"pick-storage": () => settings.go("storage"),
								"map-again": mapAgain,
								"map-column": mapColumn,
							}}
						/>
					)}
					<DialogFooter className="items-center">
						<span className="mr-auto text-muted-foreground text-sm">
							Runs as you, through the connection's record tools; Undo load
							reverses it.
						</span>
						{step === "source" && way === "dataset" && (
							<Button
								disabled={!ready || sending}
								onClick={() => (into ? send(into) : setStep("into"))}
							>
								Next
							</Button>
						)}
						{step === "into" && (
							<Button
								disabled={!ready || !target.type || sending}
								onClick={() => send()}
							>
								Next
							</Button>
						)}
						{step === "columns" && (
							<Button
								disabled={!load || remap.isPending || check.isPending}
								onClick={() =>
									load &&
									check.mutate(load.id, {
										onSuccess: (found) => {
											setPreview(found);
											setStep("preview");
										},
									})
								}
							>
								Preview
							</Button>
						)}
						{step === "preview" && preview && load && (
							<>
								<Button variant="outline" onClick={() => setStep("columns")}>
									Back
								</Button>
								<Button
									disabled={run.isPending || preview.written === 0}
									onClick={() =>
										run.mutate(load.id, {
											onSuccess: (running) => {
												onClose();
												navigate(modelPaths.load(graph, running.id));
											},
										})
									}
								>
									Write {preview.written.toLocaleString()} records
								</Button>
							</>
						)}
					</DialogFooter>
				</Form>
			</DialogContent>
		</Dialog>
	);
}
