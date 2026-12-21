/**
 * Fix values: new values typed into one record, or set on every picked record
 * of a type, with a note; Preview checks them against the stored records, then
 * Write runs the fix as a load of its own (Undo load reverses it).
 *
 * Only the fields typed are written; Clear removes a value. Each record's
 * values as shown are sent as `seen`, so a value changed since is refused and
 * Read again starts over from the stored values. The key is never fixed.
 */

import { type FieldValues, Form, FormField, useForm } from "@invana/forms";
import {
	Button,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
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
import { useAuth } from "@invana-studio/auth";
import { useCallback, useState } from "react";
import { ProblemAlert } from "@/app/ProblemAlert";
import { useGraph, useModel } from "@/model/queries";
import { counted, shown } from "./format";
import { HandPreview, Settling, useHandSteps } from "./HandSteps";
import type { HandRow, LoadView, RecordInfo } from "./queries";
import { useRecordsByKey } from "./queries";
import { nameProperty } from "./words";

const CLEARED = null;

/** What each record held for the properties typed, as shown. */
function seenOf(record: RecordInfo, names: string[]): Record<string, unknown> {
	const seen: Record<string, unknown> = {};
	for (const v of record.values)
		if (names.includes(v.property)) seen[v.property] = v.value ?? null;
	return seen;
}

export function FixDialog({
	graph,
	model,
	type,
	keys,
	onClose,
	onDone,
}: {
	graph: string;
	model: string;
	type: string;
	/** The records to fix, by key: one, or the rows picked. */
	keys: string[];
	onClose: () => void;
	/** Called once the fix has settled. */
	onDone?: (load: LoadView) => void;
}) {
	const { user } = useAuth();
	const connection = useGraph(graph).data?.connection_name;
	const version = useModel(graph, model).data?.active_version;
	const shape = version?.node_types.find((t) => t.name === type);
	const keyName = shape?.properties.find((p) => p.key)?.name ?? "its key";
	const at = `${model}${version ? ` v${version.number}` : ""}`;
	const reads = useRecordsByKey(graph, model, type, keys);
	const records = reads.flatMap((r) => (r.data ? [r.data] : []));
	const [edits, setEdits] = useState<Record<string, string | null>>({});
	const form = useForm<FieldValues>({
		defaultValues: { hand: { note: "" }, fix: {} },
	});
	const note = (form.watch("hand.note") as string) ?? "";
	const steps = useHandSteps(graph, "fix");
	const many = keys.length > 1;
	const onPreview = !!steps.preview;
	const changedSince = (steps.preview?.refusals ?? []).filter(
		(r) => r.code === "value.changed_since",
	);
	const stale = changedSince.length > 0;
	const staleProps = [
		...new Set(changedSince.map((r) => r.property).filter(Boolean)),
	].join(", ");
	const staleKeys = [
		...new Set(changedSince.map((r) => r.record_key).filter(Boolean)),
	].join(", ");
	const typed = Object.keys(edits);

	const close = () => {
		steps.discard();
		onClose();
	};
	const settled = useCallback(
		(load: LoadView) => {
			onDone?.(load);
			onClose();
		},
		[onDone, onClose],
	);
	const preview = () => {
		const rows: HandRow[] = records.map((r) => ({
			key: r.key,
			values: edits,
			seen: seenOf(r, typed),
		}));
		steps.check({ model, type, rows, note });
	};
	const readAgain = () => {
		steps.discard();
		for (const r of reads) void r.refetch();
	};
	const set = (name: string, value: string | null) => {
		const next = { ...edits };
		if (value === "") delete next[name];
		else next[name] = value;
		setEdits(next);
	};
	/** The record's name: its type's first `string` property after the key. */
	const nameProp = nameProperty(shape?.properties ?? [])?.name;
	const recordName = nameProp
		? records[0]?.values.find((v) => v.property === nameProp)?.value
		: undefined;
	const now = (name: string): string => {
		const held = records.map(
			(r) => r.values.find((v) => v.property === name)?.value,
		);
		const first = shown(held[0]);
		return held.every((v) => shown(v) === first) ? first : "Differs";
	};

	return (
		<Dialog open onOpenChange={(open) => !open && close()}>
			<DialogContent className="flex max-h-[90vh] flex-col gap-4 sm:max-w-4xl">
				<Form {...form}>
					<DialogHeader>
						<DialogTitle>
							{many
								? `Fix values of ${keys.length} ${type} records`
								: `Fix values of ${type} ${keys[0]}`}
						</DialogTitle>
						<DialogDescription>
							{many
								? `${keys.join(" · ")} · ${at} · what you type is set on all ${keys.length}`
								: [
										keys[0],
										recordName === undefined || recordName === null
											? null
											: shown(recordName),
										at,
										`matched by the key ${keyName}`,
									]
										.filter(Boolean)
										.join(" · ")}
						</DialogDescription>
					</DialogHeader>
					<StageTrail
						aria-label="Steps"
						steps={[
							{
								id: "values",
								label: "1 · Values",
								state: onPreview ? "done" : "current",
							},
							{
								id: "preview",
								label: "2 · Preview",
								state: onPreview ? "current" : "todo",
							},
						]}
					/>

					<div className="flex min-h-0 flex-col gap-4 overflow-auto [&>*]:shrink-0">
						{!onPreview && (records.length < keys.length || !shape) && (
							<Spinner />
						)}
						{!onPreview && shape && records.length === keys.length && (
							<>
								<h3 className="font-semibold text-muted-foreground text-xs tracking-wider">
									{many
										? `SET FOR ALL ${keys.length} · A FIELD LEFT EMPTY CHANGES NOTHING`
										: `VALUES · ${typed.length} CHANGED`}
								</h3>
								<Table>
									<TableHeader>
										<TableRow>
											<TableHead>Property</TableHead>
											<TableHead>Range</TableHead>
											<TableHead>
												{many ? `Now, across the ${keys.length}` : "Now"}
											</TableHead>
											<TableHead>New value</TableHead>
											<TableHead>
												<span className="sr-only">Clear</span>
											</TableHead>
										</TableRow>
									</TableHeader>
									<TableBody>
										{shape.properties.map((p) => {
											const value = edits[p.name];
											const cleared = p.name in edits && value === CLEARED;
											return (
												<TableRow
													key={p.name}
													className={p.name in edits ? "bg-primary/10" : ""}
												>
													<TableCell className="font-semibold">
														{p.name}
														{p.key ? (
															<span className="font-normal text-muted-foreground text-sm">
																{" "}
																key
															</span>
														) : null}
													</TableCell>
													<TableCell className="text-muted-foreground">
														{p.range}
													</TableCell>
													<TableCell className="font-mono">
														{now(p.name)}
													</TableCell>
													<TableCell>
														{p.key ? (
															<span className="text-muted-foreground text-sm">
																The key stays; to rename, add a record and merge
															</span>
														) : (
															<FormField.ObjectField
																control={form.control}
																name="fix"
																fields={[
																	{
																		name: p.name,
																		type: "text",
																		label: `New ${p.name}`,
																		hideLabel: true,
																		placeholder: cleared
																			? "Cleared"
																			: "Leave as it is",
																		disabled: cleared,
																	},
																]}
																labelPosition="top"
																columns={1}
																onFieldChange={(name, v) =>
																	set(name, String(v))
																}
															/>
														)}
													</TableCell>
													<TableCell>
														{!p.key &&
															(cleared ? (
																<Button
																	size="xs"
																	variant="ghost"
																	onClick={() => set(p.name, "")}
																>
																	Keep
																</Button>
															) : (
																<Button
																	size="xs"
																	variant="ghost"
																	aria-label={`Clear ${p.name}`}
																	onClick={() => {
																		set(p.name, CLEARED);
																		form.setValue(`fix.${p.name}`, "");
																	}}
																>
																	Clear
																</Button>
															))}
													</TableCell>
												</TableRow>
											);
										})}
									</TableBody>
								</Table>
								<p className="text-muted-foreground text-sm">
									Only the fields you type are written
									{many ? ", on every record" : ""}. Clear removes the value; a
									required property cannot be cleared.
								</p>
								<FormField.ObjectField
									control={form.control}
									name="hand"
									fields={[
										{
											name: "note",
											type: "textarea",
											label: "Why, kept with the fix (optional)",
											rows: 2,
										},
									]}
									labelPosition="top"
									columns={1}
								/>
							</>
						)}

						{steps.preview && (
							<>
								{stale && (
									<div
										role="alert"
										className="flex items-center gap-2.5 border border-warning bg-secondary px-3 py-2.5"
									>
										<StatusDot tone="warning" size="sm" />
										<span className="grow">
											{staleProps || "A value"} changed since you opened this.
											Nothing is written for {staleKeys || "that record"} until
											you read the values again.
										</span>
										<Button size="xs" variant="outline" onClick={readAgain}>
											Read the values again
										</Button>
									</div>
								)}
								<HandPreview
									preview={steps.preview}
									fixedCaption={
										many
											? `${steps.preview.updated.toLocaleString()} of ${keys.length} picked; ${steps.preview.unchanged.toLocaleString()} already hold it`
											: `${keys[0]}, matched by ${keyName}`
									}
								/>
							</>
						)}
					</div>

					{steps.error && <ProblemAlert error={steps.error} />}
					<DialogFooter className="items-center">
						<span className="mr-auto text-muted-foreground text-sm">
							Runs as {user?.display_name ?? "you"} through update_records
							{connection ? ` on ${connection}` : ""}. A fix is a load of its
							own: it shows in Loads, and Undo load reverses it.
						</span>
						{steps.writing && (
							<Settling graph={graph} id={steps.writing} onSettled={settled} />
						)}
						{!onPreview ? (
							<>
								<Button variant="outline" onClick={close}>
									Cancel
								</Button>
								<Button
									disabled={!typed.length || steps.busy}
									onClick={preview}
								>
									Preview
								</Button>
							</>
						) : (
							<>
								<Button
									variant="outline"
									disabled={steps.busy}
									onClick={steps.discard}
								>
									Back
								</Button>
								<Button
									disabled={steps.busy || !steps.preview?.written}
									onClick={steps.write}
								>
									{steps.preview?.written
										? `Write ${counted(steps.preview.values_changed, "value")}`
										: "Nothing to write"}
								</Button>
							</>
						)}
					</DialogFooter>
				</Form>
			</DialogContent>
		</Dialog>
	);
}
