/**
 * Upload: a file into one type of a model, in four steps — File, Into a type,
 * Columns, Preview — then Write. The file goes to the engine when the type is
 * picked, as a draft load with a mapping suggested by column name; each change
 * to a column is saved to the draft; Preview checks every row, nothing written;
 * Write runs it and opens the load. Close before Write discards the draft.
 *
 * Opened from a type's records, the type is already picked.
 */
import { FileDrop } from "@invana/forms";
import {
	Button,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	MetricGrid,
	MetricTile,
	RichSelect,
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
import { problemMessage } from "@invana-studio/api-client";
import { useState } from "react";
import { useNavigate } from "react-router";
import { modelPaths } from "@/model/paths";
import { useModel, useModels } from "@/model/queries";
import { shown } from "./format";
import {
	discardLoad,
	type LoadPreview,
	type LoadView,
	type Mapping,
	useMapLoad,
	usePreviewLoad,
	useRunLoad,
	useUpload,
} from "./queries";

type Step = "file" | "into" | "columns" | "preview";
const STEPS: { id: Step; label: string }[] = [
	{ id: "file", label: "1 · File" },
	{ id: "into", label: "2 · Into a type" },
	{ id: "columns", label: "3 · Columns" },
	{ id: "preview", label: "4 · Preview" },
];
const NOT_LOADED = "";
const MAX_BYTES = 500_000_000;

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
	onClose,
}: {
	graph: string;
	/** The type to load into; left out, Upload asks for it. */
	into?: { model: string; type: string };
	onClose: () => void;
}) {
	const navigate = useNavigate();
	const [step, setStep] = useState<Step>("file");
	const [file, setFile] = useState<File | null>(null);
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
	const remap = useMapLoad(graph);
	const check = usePreviewLoad(graph);
	const run = useRunLoad(graph);
	const error = upload.error ?? remap.error ?? check.error ?? run.error;

	const close = () => {
		if (load && load.state === "draft") void discardLoad(graph, load.id);
		onClose();
	};
	const send = (picked: File, to = target) =>
		upload.mutate(
			{ file: picked, ...to },
			{
				onSuccess: (made) => {
					setLoad(made);
					setStep("columns");
				},
			},
		);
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

	return (
		<Dialog open onOpenChange={(open) => !open && close()}>
			<DialogContent className="flex max-h-[90vh] flex-col gap-4 sm:max-w-4xl">
				<DialogHeader>
					<DialogTitle>
						Upload
						{target.type ? ` into ${target.model} › ${target.type}` : ""}
					</DialogTitle>
					<DialogDescription>
						{file
							? `${file.name} · ${(file.size / 1024).toFixed(0)} KB${load ? ` · ${load.columns.length} columns` : ""}`
							: "A CSV, JSON or JSON Lines file; every row is checked against the model before anything is written."}
					</DialogDescription>
				</DialogHeader>
				<StageTrail steps={trail(step)} aria-label="Steps" />

				<div className="min-h-0 overflow-auto">
					{step === "file" && (
						<FileDrop
							accept=".csv,.json,.jsonl"
							maxBytes={MAX_BYTES}
							onFiles={([picked]) => {
								if (!picked) return;
								setFile(picked);
								if (into) send(picked, into);
								else setStep("into");
							}}
						>
							Drop a CSV, JSON or JSON Lines file here, or click to pick one
						</FileDrop>
					)}

					{step === "into" && (
						<div className="flex flex-wrap items-center gap-3">
							<RichSelect
								label="Model"
								triggerAriaLabel="Model"
								placeholder="Pick a model"
								value={target.model}
								options={models
									.filter((m) => m.active)
									.map((m) => ({ value: m.name, label: m.name }))}
								onChange={(v) => setTarget({ model: v as string, type: "" })}
							/>
							<RichSelect
								label="Type"
								triggerAriaLabel="Type"
								placeholder="Pick a type"
								value={target.type}
								options={types.map((t) => ({ value: t.name, label: t.name }))}
								onChange={(v) => setTarget({ ...target, type: v as string })}
							/>
						</div>
					)}

					{step === "columns" && load && (
						<div className="flex flex-col gap-3">
							{isEdge && (
								<div className="flex flex-wrap items-center gap-3">
									<span className="text-sm">
										Each row joins the record whose key is in
									</span>
									<RichSelect
										label="From"
										triggerAriaLabel="The source's key column"
										value={load.mapping.source ?? NOT_LOADED}
										options={endColumns}
										onChange={(v) => setEnd("source", v as string)}
									/>
									<span className="text-sm">to the one in</span>
									<RichSelect
										label="To"
										triggerAriaLabel="The target's key column"
										value={load.mapping.target ?? NOT_LOADED}
										options={endColumns}
										onChange={(v) => setEnd("target", v as string)}
									/>
								</div>
							)}
							<div className="border">
								<Table>
									<TableHeader>
										<TableRow>
											<TableHead>Column in the file</TableHead>
											<TableHead>Property</TableHead>
										</TableRow>
									</TableHeader>
									<TableBody>
										{columns.map((c) => {
											const point = Object.entries(load.mapping.points).find(
												([, pair]) => pair.includes(c),
											);
											const end =
												c === load.mapping.source || c === load.mapping.target;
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
															<RichSelect
																triggerAriaLabel={`Property for ${c}`}
																value={load.mapping.columns[c] ?? NOT_LOADED}
																options={properties}
																onChange={(v) => setColumn(c, v as string)}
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
				</div>

				{error && (
					<p role="alert" className="text-destructive text-sm">
						{problemMessage(error)}
					</p>
				)}
				<DialogFooter className="items-center">
					<span className="mr-auto text-muted-foreground text-sm">
						Runs as you, through the connection's record tools; Undo load
						reverses it.
					</span>
					{step === "into" && (
						<Button
							disabled={!file || !target.type || upload.isPending}
							onClick={() => file && send(file)}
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
			</DialogContent>
		</Dialog>
	);
}
