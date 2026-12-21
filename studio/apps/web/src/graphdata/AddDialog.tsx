/**
 * Add by hand: new records typed into one node type, a form each, with a
 * note; Preview checks them (a key already held is refused), then Write runs
 * them as a load of their own and opens it. Opened from a type's records, the
 * type is already picked; from Loads, it is asked for first.
 */

import {
	type FieldConfig,
	type FieldValues,
	Form,
	FormField,
	useForm,
} from "@invana/forms";
import {
	Badge,
	Button,
	Dialog,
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
import { useAuth } from "@invana-studio/auth";
import { useCallback, useState } from "react";
import { useNavigate } from "react-router";
import { ProblemAlert } from "@/app/ProblemAlert";
import { modelPaths } from "@/model/paths";
import { useGraph, useModel, useModels } from "@/model/queries";
import { counted } from "./format";
import { Settling, useHandSteps } from "./HandSteps";
import type { HandRow, LoadPreview, LoadView } from "./queries";

type Step = "into" | "records" | "preview";
type Typed = Record<string, string>;

function trail(at: Step): StageTrailStep[] {
	const steps: { id: Step; label: string }[] = [
		{ id: "into", label: "Into a type" },
		{ id: "records", label: "Records" },
		{ id: "preview", label: "Preview" },
	];
	const index = steps.findIndex((s) => s.id === at);
	return steps.map((s, i) => ({
		id: s.id,
		label: `${i + 1} · ${s.label}`,
		state: i < index ? "done" : i === index ? "current" : "todo",
	}));
}

/**
 * What an add would do: the engine's counts, then a row per typed record, new
 * or refused with the engine's reason. A typed record is its row, from 1.
 */
function AddPreview({
	preview,
	records,
	keyName,
	shown,
	type,
}: {
	preview: LoadPreview;
	records: Typed[];
	/** The key property's name. */
	keyName: string;
	/** The required properties shown beside the key. */
	shown: string[];
	type: string;
}) {
	return (
		<div className="flex flex-col gap-3">
			<MetricGrid columns={3}>
				<MetricTile
					label="To add"
					value={preview.created.toLocaleString()}
					caption={`new ${type} records`}
				/>
				<MetricTile
					label="Refused"
					value={preview.refused.toLocaleString()}
					caption={
						preview.refused ? "kept out, with its reason" : "nothing kept out"
					}
					tone={preview.refused ? "warning" : undefined}
					flagged={preview.refused > 0}
				/>
				<MetricTile
					label="Changed"
					value={preview.updated.toLocaleString()}
					caption="an add never changes a record"
				/>
			</MetricGrid>
			<Table>
				<TableHeader>
					<TableRow>
						<TableHead>#</TableHead>
						<TableHead>{keyName}</TableHead>
						{shown.map((name) => (
							<TableHead key={name}>{name}</TableHead>
						))}
						<TableHead>Result</TableHead>
					</TableRow>
				</TableHeader>
				<TableBody>
					{records.map((r, index) => {
						const refusal = preview.refusals.find((x) => x.row === index + 1);
						return (
							<TableRow
								// biome-ignore lint/suspicious/noArrayIndexKey: a typed record is its place
								key={index}
							>
								<TableCell className="font-mono text-muted-foreground">
									{index + 1}
								</TableCell>
								<TableCell className="font-mono font-semibold">
									{r[keyName] ?? ""}
								</TableCell>
								{shown.map((name) => (
									<TableCell key={name}>{r[name] ?? ""}</TableCell>
								))}
								<TableCell>
									<span
										className={`inline-flex items-center gap-1.5 ${refusal ? "text-warning" : "text-muted-foreground"}`}
									>
										<StatusDot
											tone={refusal ? "warning" : "success"}
											size="xs"
										/>
										{refusal ? `Refused: ${refusal.message}` : "New record"}
									</span>
								</TableCell>
							</TableRow>
						);
					})}
				</TableBody>
			</Table>
		</div>
	);
}

export function AddDialog({
	graph,
	into,
	onClose,
}: {
	graph: string;
	/** The node type to add into; left out, Add by hand asks for it. */
	into?: { model: string; type: string };
	onClose: () => void;
}) {
	const navigate = useNavigate();
	const { user } = useAuth();
	const connection = useGraph(graph).data?.connection_name;
	const [target, setTarget] = useState(into ?? { model: "", type: "" });
	const [step, setStep] = useState<Step>(into ? "records" : "into");
	const form = useForm<FieldValues>({
		defaultValues: {
			records: [{}],
			hand: { note: "" },
			into: { model: into?.model ?? "", type: into?.type ?? "" },
		},
	});
	const records = form.watch("records") as Typed[];
	const note = (form.watch("hand.note") as string) ?? "";
	const setRecords = (next: Typed[]) => form.setValue("records", next);
	const models = useModels(graph).data ?? [];
	const version = useModel(graph, target.model).data?.active_version;
	const shape = version?.node_types.find((t) => t.name === target.type);
	const properties = shape?.properties ?? [];
	const key = properties.find((p) => p.key);
	const fieldsOf = (): FieldConfig[] =>
		properties.map((p) => ({
			name: p.name,
			type: "text",
			label: `${p.name} · ${p.range}${p.key ? " · key" : ""}${p.key || p.required ? ", required" : ""}`,
			placeholder: p.key || p.required ? "Required" : "Optional",
		}));
	const steps = useHandSteps(graph, "add");

	const close = () => {
		steps.discard();
		onClose();
	};
	const settled = useCallback(
		(load: LoadView) => {
			onClose();
			navigate(modelPaths.load(graph, load.id));
		},
		[graph, navigate, onClose],
	);
	const keyed = records.every((r) => key && r[key.name]?.trim());
	const preview = () => {
		if (!key) return;
		const rows: HandRow[] = records.map((r) => ({
			key: (r[key.name] ?? "").trim(),
			values: Object.fromEntries(
				Object.entries(r).filter(
					([name, v]) => name !== key.name && typeof v === "string" && v.trim(),
				),
			),
			seen: {},
		}));
		steps.check({ model: target.model, type: target.type, rows, note });
		setStep("preview");
	};
	const back = () => {
		steps.discard();
		setStep("records");
	};

	return (
		<Dialog open onOpenChange={(open) => !open && close()}>
			<DialogContent className="flex max-h-[90vh] flex-col gap-4 sm:max-w-4xl">
				<Form {...form}>
					<DialogHeader>
						<DialogTitle>
							Add by hand
							{target.type ? ` into ${target.model} › ${target.type}` : ""}
						</DialogTitle>
						<DialogDescription>
							New records only: a key a record already holds is refused. More
							than a few? Upload a file.
						</DialogDescription>
					</DialogHeader>
					<StageTrail steps={trail(step)} aria-label="Steps" />

					<div className="flex min-h-0 flex-col gap-4 overflow-auto [&>*]:shrink-0">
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
										placeholder: "Pick a node type",
										options: (version?.node_types ?? []).map((t) => ({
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

						{step === "records" && (
							<>
								<div className="flex items-center gap-2">
									<span className="text-muted-foreground text-sm">Into</span>
									<Badge variant="outline" size="sm">
										{target.model}
										{version ? ` v${version.number}` : ""} › {target.type}
										{key ? ` · key ${key.name}` : ""}
									</Badge>
									<Button
										size="xs"
										variant="ghost"
										onClick={() => setStep("into")}
									>
										Change
									</Button>
								</div>
								{records.map((_record, index) => (
									<section
										// biome-ignore lint/suspicious/noArrayIndexKey: the forms have no identity but their place
										key={index}
										aria-label={`Record ${index + 1}`}
										className="flex flex-col gap-2.5 border px-3.5 py-3"
									>
										<div className="flex items-center gap-2">
											<h3 className="grow font-semibold text-muted-foreground text-xs tracking-wider">
												RECORD {index + 1}
											</h3>
											{records.length > 1 && (
												<Button
													size="xs"
													variant="ghost"
													aria-label={`Remove record ${index + 1}`}
													onClick={() =>
														setRecords(records.filter((_, i) => i !== index))
													}
												>
													Remove
												</Button>
											)}
										</div>
										<FormField.ObjectField
											control={form.control}
											name={`records.${index}`}
											fields={fieldsOf()}
											labelPosition="top"
											columns={3}
										/>
									</section>
								))}
								<div>
									<Button
										size="sm"
										variant="outline"
										onClick={() => setRecords([...records, {}])}
									>
										Add another record
									</Button>
								</div>
								<FormField.ObjectField
									control={form.control}
									name="hand"
									fields={[
										{
											name: "note",
											type: "textarea",
											label: "Why, kept with the load (optional)",
											rows: 2,
										},
									]}
									labelPosition="top"
									columns={1}
								/>
							</>
						)}

						{step === "preview" && steps.preview && key && (
							<AddPreview
								preview={steps.preview}
								records={records}
								keyName={key.name}
								shown={properties
									.filter((p) => p.required && !p.key)
									.map((p) => p.name)}
								type={target.type}
							/>
						)}
					</div>

					{steps.error && <ProblemAlert error={steps.error} />}
					<DialogFooter className="items-center">
						<span className="mr-auto text-muted-foreground text-sm">
							Runs as {user?.display_name ?? "you"} through create_records
							{connection ? ` on ${connection}` : ""}. Shows in Loads as “Added
							by hand”; Undo load removes the records again.
						</span>
						{steps.writing && (
							<Settling graph={graph} id={steps.writing} onSettled={settled} />
						)}
						{step === "into" && (
							<Button
								disabled={!target.type}
								onClick={() => setStep("records")}
							>
								Next
							</Button>
						)}
						{step === "records" && (
							<>
								<Button variant="outline" onClick={() => setStep("into")}>
									Back
								</Button>
								<Button disabled={!keyed || steps.busy} onClick={preview}>
									Preview
								</Button>
							</>
						)}
						{step === "preview" && (
							<>
								<Button variant="outline" disabled={steps.busy} onClick={back}>
									Back
								</Button>
								<Button
									disabled={steps.busy || !steps.preview?.created}
									onClick={steps.write}
								>
									{steps.preview?.created
										? `Add ${counted(steps.preview.created, "record")}`
										: "Nothing to add"}
								</Button>
							</>
						)}
					</DialogFooter>
				</Form>
			</DialogContent>
		</Dialog>
	);
}
