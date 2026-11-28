/**
 * Merge: the picked records of one node type folded into one. Pick the record
 * that keeps its key, and per property whose value it keeps; Preview reads the
 * engine's plan (the values after, the edges moved and dropped, or the edges of
 * types the model does not declare, which refuse it); Merge runs it as a load of
 * its own, which Undo load reverses, and opens it.
 *
 * Until a value is picked, a row shows the survivor's value, or the first
 * picked record's where the survivor has none — the engine's own default; only
 * the rows changed by hand are sent as `keep`.
 */
import {
	type FieldValues,
	Form,
	FormField,
	RadioGroup,
	RadioGroupItem,
	useForm,
} from "@invana/forms";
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
	Spinner,
	StageTrail,
	StatusDot,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useCallback, useId, useState } from "react";
import { useNavigate } from "react-router";
import { modelPaths } from "@/model/paths";
import { useModel } from "@/model/queries";
import { counted, shown } from "./format";
import { Settling } from "./HandSteps";
import {
	discardLoad,
	type LoadView,
	type MergePreview,
	type RecordInfo,
	useMergeRecords,
	usePreviewMerge,
	useRecordsByKey,
	useRunLoad,
} from "./queries";

function heldValue(record: RecordInfo, property: string): unknown {
	return record.values.find((v) => v.property === property)?.value;
}

export function MergeDialog({
	graph,
	model,
	type,
	keys,
	onClose,
}: {
	graph: string;
	model: string;
	type: string;
	/** The picked records, by key: 2 to 10. */
	keys: string[];
	onClose: () => void;
}) {
	const navigate = useNavigate();
	const id = useId();
	const shape = useModel(graph, model).data?.active_version?.node_types.find(
		(t) => t.name === type,
	);
	const reads = useRecordsByKey(graph, model, type, keys);
	const records = reads.flatMap((r) => (r.data ? [r.data] : []));
	const [survivor, setSurvivor] = useState(keys[0]);
	const [keep, setKeep] = useState<Record<string, string>>({});
	const form = useForm<FieldValues>({ defaultValues: { hand: { note: "" } } });
	const note = (form.watch("hand.note") as string) ?? "";
	const [draft, setDraft] = useState<LoadView | null>(null);
	const [preview, setPreview] = useState<MergePreview | null>(null);
	const [writing, setWriting] = useState<string | null>(null);
	const make = useMergeRecords(graph);
	const check = usePreviewMerge(graph);
	const run = useRunLoad(graph);
	const busy = make.isPending || check.isPending || run.isPending || !!writing;
	const error = make.error ?? check.error ?? run.error;
	const ordered = [
		...records.filter((r) => String(r.key) === survivor),
		...records.filter((r) => String(r.key) !== survivor),
	];

	const drop = () => {
		if (draft && !writing) void discardLoad(graph, draft.id);
		setDraft(null);
		setPreview(null);
	};
	const close = () => {
		drop();
		onClose();
	};
	const settled = useCallback(
		(load: LoadView) => {
			onClose();
			navigate(modelPaths.load(graph, load.id));
		},
		[graph, navigate, onClose],
	);
	const picked = (property: string): string => {
		if (keep[property]) return keep[property];
		const held = ordered.find((r) => {
			const v = heldValue(r, property);
			return v !== undefined && v !== null;
		});
		return String((held ?? ordered[0])?.key ?? survivor);
	};
	const previewIt = () =>
		make.mutate(
			{
				model,
				type,
				into: survivor,
				from: keys.filter((k) => k !== survivor),
				keep,
				note,
			},
			{
				onSuccess: (made) => {
					setDraft(made);
					check.mutate(made.id, { onSuccess: setPreview });
				},
			},
		);
	const others = keys.filter((k) => k !== survivor);

	return (
		<Dialog open onOpenChange={(open) => !open && close()}>
			<DialogContent className="flex max-h-[90vh] flex-col gap-4 sm:max-w-5xl">
				<Form {...form}>
					<DialogHeader>
						<DialogTitle>
							Merge {others.join(", ")} into {survivor}
						</DialogTitle>
						<DialogDescription>
							{type} · {model} · {survivor} keeps its key; the others are
							removed and their edges move to it
						</DialogDescription>
					</DialogHeader>
					<StageTrail
						aria-label="Steps"
						steps={[
							{
								id: "compare",
								label: "1 · Compare",
								state: preview ? "done" : "current",
							},
							{
								id: "preview",
								label: "2 · Preview",
								state: preview ? "current" : "todo",
							},
						]}
					/>

					<div className="flex min-h-0 flex-col gap-4 overflow-auto">
						{!preview && (records.length < keys.length || !shape) && (
							<Spinner />
						)}
						{!preview && shape && records.length === keys.length && (
							<>
								<RadioGroup
									aria-label="Keeps its key"
									value={survivor}
									onValueChange={(next) => {
										setSurvivor(next);
										setKeep({});
									}}
									className="flex flex-wrap items-center gap-3"
								>
									<span className="font-semibold text-muted-foreground text-xs tracking-wider">
										KEEPS ITS KEY
									</span>
									{keys.map((k) => (
										<label
											key={k}
											htmlFor={`${id}-survivor-${k}`}
											className="flex items-center gap-2 border px-3 py-1.5"
										>
											<RadioGroupItem value={k} id={`${id}-survivor-${k}`} />
											<span className="font-mono font-semibold">{k}</span>
										</label>
									))}
								</RadioGroup>

								<div className="border">
									<Table>
										<TableHeader>
											<TableRow>
												<TableHead>Property</TableHead>
												{ordered.map((r) => (
													<TableHead key={String(r.key)}>
														{String(r.key)}
														{String(r.key) === survivor
															? " · keeps its key"
															: " · removed"}
													</TableHead>
												))}
											</TableRow>
										</TableHeader>
										<TableBody>
											{shape.properties.map((p) => {
												const values = ordered.map((r) =>
													shown(heldValue(r, p.name)),
												);
												const same = values.every((v) => v === values[0]);
												if (p.key || same)
													return (
														<TableRow key={p.name}>
															<TableCell className="font-semibold">
																{p.name}
																<span className="font-normal text-muted-foreground text-sm">
																	{p.key ? " key" : " · same in all"}
																</span>
															</TableCell>
															{ordered.map((r, i) => (
																<TableCell
																	key={String(r.key)}
																	className="font-mono text-muted-foreground"
																>
																	{values[i]}
																</TableCell>
															))}
														</TableRow>
													);
												return (
													<RadioGroup
														key={p.name}
														asChild
														aria-label={`The ${p.name} ${survivor} keeps`}
														value={picked(p.name)}
														onValueChange={(next) =>
															setKeep({ ...keep, [p.name]: next })
														}
														className="table-row"
													>
														<TableRow>
															<TableCell className="font-semibold">
																{p.name}
															</TableCell>
															{ordered.map((r, i) => {
																const k = String(r.key);
																const cell = `${id}-${p.name}-${k}`;
																return (
																	<TableCell key={k}>
																		<label
																			htmlFor={cell}
																			className={`flex items-center gap-2 border px-2 py-1 ${picked(p.name) === k ? "border-primary bg-accent" : ""}`}
																		>
																			<RadioGroupItem value={k} id={cell} />
																			<span className="font-mono">
																				{values[i]}
																			</span>
																		</label>
																	</TableCell>
																);
															})}
														</TableRow>
													</RadioGroup>
												);
											})}
										</TableBody>
									</Table>
								</div>
								<p className="text-muted-foreground text-sm">
									Where {survivor} has no value, a merged record's is picked for
									you. A unique value a merged record holds is free once it is
									removed.
								</p>
								<FormField.ObjectField
									control={form.control}
									name="hand"
									fields={[
										{
											name: "note",
											type: "textarea",
											label: "Why, kept with the merge (optional)",
											rows: 2,
										},
									]}
									labelPosition="top"
									columns={1}
								/>
							</>
						)}

						{preview && (
							<div className="flex flex-col gap-3">
								{preview.other_edges.length > 0 && (
									<div
										role="alert"
										className="flex flex-col gap-1.5 border border-warning bg-secondary px-3 py-2.5"
									>
										<span className="flex items-center gap-2.5 font-semibold">
											<StatusDot tone="warning" size="sm" />
											{others.join(", ")} has edges {model} does not declare, so
											nothing is merged
										</span>
										<span className="text-sm">
											{preview.other_edges
												.map(
													(c) =>
														`${c.count.toLocaleString()} ${c.type} ${c.direction === "out" ? "to" : "from"} ${c.other}`,
												)
												.join(" · ")}
										</span>
										<span className="text-muted-foreground text-sm">
											A merge moves only {model}'s own edge types.
										</span>
									</div>
								)}
								<MetricGrid columns={4}>
									<MetricTile
										label="Records merged"
										value={preview.merged.toLocaleString()}
										caption={`removed into ${survivor}`}
									/>
									<MetricTile
										label="Values changed"
										value={preview.values_changed.toLocaleString()}
										caption={`on ${survivor}`}
									/>
									<MetricTile
										label="Edges moved"
										value={preview.edges_moved.toLocaleString()}
										caption={`made again on ${survivor}`}
									/>
									<MetricTile
										label="Edges dropped"
										value={preview.edges_dropped.toLocaleString()}
										caption={`${survivor} had them, or they would join it to itself`}
									/>
								</MetricGrid>
								<div className="border">
									<Table>
										<TableHeader>
											<TableRow>
												<TableHead>Property</TableHead>
												<TableHead>{survivor} after the merge</TableHead>
												<TableHead>From</TableHead>
											</TableRow>
										</TableHeader>
										<TableBody>
											{preview.values.map((v) => (
												<TableRow
													key={v.property}
													className={v.changed ? "bg-accent" : ""}
												>
													<TableCell className="font-semibold">
														{v.property}
													</TableCell>
													<TableCell className="font-mono">
														{shown(v.value)}
													</TableCell>
													<TableCell className="font-mono text-muted-foreground">
														{String(v.taken_from)}
													</TableCell>
												</TableRow>
											))}
										</TableBody>
									</Table>
								</div>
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
							Runs as you, through create_records, update_records and
							delete_records. Undo load brings the merged records and their
							edges back.
						</span>
						{writing && (
							<Settling graph={graph} id={writing} onSettled={settled} />
						)}
						{!preview ? (
							<>
								<Button variant="outline" onClick={close}>
									Cancel
								</Button>
								<Button
									disabled={busy || records.length < keys.length}
									onClick={previewIt}
								>
									Preview
								</Button>
							</>
						) : (
							<>
								<Button variant="outline" disabled={busy} onClick={drop}>
									Back
								</Button>
								<Button
									disabled={busy || preview.other_edges.length > 0}
									onClick={() =>
										draft &&
										run.mutate(draft.id, {
											onSuccess: (running) => setWriting(running.id),
										})
									}
								>
									{preview.other_edges.length > 0
										? "Nothing to merge"
										: `Merge ${counted(preview.merged, "record")} into ${survivor}`}
								</Button>
							</>
						)}
					</DialogFooter>
				</Form>
			</DialogContent>
		</Dialog>
	);
}
