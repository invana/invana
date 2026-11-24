/**
 * Add by hand: new records typed into one node type, a form each, with a
 * note; Preview checks them (a key already held is refused), then Write runs
 * them as a load of their own and opens it. Opened from a type's records, the
 * type is already picked; from Loads, it is asked for first.
 */
import { Input, Textarea } from "@invana/forms";
import {
	Button,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	RichSelect,
	StageTrail,
	type StageTrailStep,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useCallback, useId, useState } from "react";
import { useNavigate } from "react-router";
import { modelPaths } from "@/model/paths";
import { useModel, useModels } from "@/model/queries";
import { counted } from "./format";
import { HandPreview, Settling, useHandSteps } from "./HandSteps";
import type { HandRow, LoadView } from "./queries";

type Step = "into" | "records" | "preview";
type Typed = Record<string, string>;

function trail(at: Step, asked: boolean): StageTrailStep[] {
	const steps: { id: Step; label: string }[] = [
		...(asked ? [{ id: "into" as Step, label: "Into a type" }] : []),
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
	const [target, setTarget] = useState(into ?? { model: "", type: "" });
	const [step, setStep] = useState<Step>(into ? "records" : "into");
	const [records, setRecords] = useState<Typed[]>([{}]);
	const [note, setNote] = useState("");
	const models = useModels(graph).data ?? [];
	const version = useModel(graph, target.model).data?.active_version;
	const shape = version?.node_types.find((t) => t.name === target.type);
	const properties = shape?.properties ?? [];
	const key = properties.find((p) => p.key);
	const steps = useHandSteps(graph, "add");
	const id = useId();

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
			key: r[key.name].trim(),
			values: Object.fromEntries(
				Object.entries(r).filter(([name, v]) => name !== key.name && v.trim()),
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
				<DialogHeader>
					<DialogTitle>
						Add by hand
						{target.type ? ` into ${target.model} › ${target.type}` : ""}
					</DialogTitle>
					<DialogDescription>
						New records only: a key a record already holds is refused. More than
						a few? Upload a file.
					</DialogDescription>
				</DialogHeader>
				<StageTrail steps={trail(step, !into)} aria-label="Steps" />

				<div className="flex min-h-0 flex-col gap-4 overflow-auto">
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
								placeholder="Pick a node type"
								value={target.type}
								options={(version?.node_types ?? []).map((t) => ({
									value: t.name,
									label: t.name,
								}))}
								onChange={(v) => setTarget({ ...target, type: v as string })}
							/>
						</div>
					)}

					{step === "records" && (
						<>
							{records.map((record, index) => (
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
									<div className="grid grid-cols-3 gap-3">
										{properties.map((p) => (
											<label
												key={p.name}
												htmlFor={`${id}-${index}-${p.name}`}
												className="flex flex-col gap-1.5 text-muted-foreground text-sm"
											>
												<span>
													<span className="font-semibold text-foreground">
														{p.name}
													</span>{" "}
													· {p.range}
													{p.key ? " · key" : ""}
													{p.key || p.required ? ", required" : ""}
												</span>
												<Input
													id={`${id}-${index}-${p.name}`}
													className="h-8"
													placeholder={
														p.key || p.required ? "Required" : "Optional"
													}
													value={record[p.name] ?? ""}
													onChange={(e) =>
														setRecords(
															records.map((r, i) =>
																i === index
																	? { ...r, [p.name]: e.target.value }
																	: r,
															),
														)
													}
												/>
											</label>
										))}
									</div>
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
							<label
								htmlFor={`${id}-note`}
								className="flex flex-col gap-1.5 text-muted-foreground text-sm"
							>
								Why, kept with the load (optional)
								<Textarea
									id={`${id}-note`}
									rows={2}
									value={note}
									onChange={(e) => setNote(e.target.value)}
								/>
							</label>
						</>
					)}

					{step === "preview" && steps.preview && (
						<HandPreview preview={steps.preview} how="add" />
					)}
				</div>

				{steps.error && (
					<p role="alert" className="text-destructive text-sm">
						{problemMessage(steps.error)}
					</p>
				)}
				<DialogFooter className="items-center">
					<span className="mr-auto text-muted-foreground text-sm">
						Runs as you, through create_records. Shows in Loads as Added by
						hand; Undo load removes the records again.
					</span>
					{steps.writing && (
						<Settling graph={graph} id={steps.writing} onSettled={settled} />
					)}
					{step === "into" && (
						<Button disabled={!target.type} onClick={() => setStep("records")}>
							Next
						</Button>
					)}
					{step === "records" && (
						<>
							{!into && (
								<Button variant="outline" onClick={() => setStep("into")}>
									Back
								</Button>
							)}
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
			</DialogContent>
		</Dialog>
	);
}
