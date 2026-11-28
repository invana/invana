/**
 * New model: start blank, from a starter, from a file, or from the data (pick
 * labels; the engine drafts types from them and says why for each choice,
 * which this dialog shows once before opening the model). A file is LinkML
 * (`.yaml`) or an OWL / RDFS ontology, its format from its extension; an
 * ontology's classes are picked first (`OntologyPicker`). Each opens as a
 * draft (v1), so nothing is live until it is published.
 */
import {
	type FieldConfig,
	FieldGroup,
	type FieldValues,
	Form,
	FormField,
	Input,
	Label,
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
	Spinner,
	ToggleGroup,
	ToggleGroupItem,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useState } from "react";
import { useNavigate } from "react-router";
import { useSchema } from "@/connections/queries";
import { MAX_UNPICKED, OntologyPicker } from "./OntologyPicker";
import { modelPaths } from "./paths";
import {
	type FromData,
	type ImportFormat,
	useCreateModel,
	useDraftFromData,
	useGraph,
	useStarters,
} from "./queries";

type From = "blank" | "starter" | "file" | "data";

/** The files a model imports from; the format is read from the extension. */
const ACCEPT = ".yaml,.yml,.ttl,.owl,.rdf,.xml,.jsonld,.nt";
const formatOf = (filename: string): ImportFormat =>
	/\.ya?ml$/i.test(filename) ? "linkml" : "owl";

export function NewModelDialog({
	graph,
	open,
	onOpenChange,
	start = "blank",
}: {
	graph: string;
	open: boolean;
	onOpenChange: (open: boolean) => void;
	/** The way in it opens on; Home's "Import a model" opens on `file`. */
	start?: From;
}) {
	const navigate = useNavigate();
	const create = useCreateModel(graph);
	const fromData = useDraftFromData(graph);
	const starters = useStarters(graph);
	const connection = useGraph(graph).data?.connection_id ?? "";
	const [from, setFrom] = useState<From>(start);
	const form = useForm<FieldValues>({
		defaultValues: {
			model: { name: "", description: "", starter: "", labels: [] },
		},
	});
	const { name, description, starter, labels } = form.watch("model") as {
		name: string;
		description: string;
		starter: string;
		labels: string[];
	};
	const [file, setFile] = useState<{
		content: string;
		format: ImportFormat;
	} | null>(null);
	const [picked, setPicked] = useState<string[]>([]);
	const [classCount, setClassCount] = useState<number | null>(null);
	const [drafted, setDrafted] = useState<FromData | null>(null);
	const schema = useSchema(connection, open && from === "data" && !!connection);

	const ready =
		(from === "blank" && name.trim() !== "") ||
		(from === "starter" && starter !== "") ||
		(from === "file" &&
			file !== null &&
			(file.format === "linkml" ||
				(classCount !== null &&
					(picked.length > 0 || classCount <= MAX_UNPICKED)))) ||
		(from === "data" && name.trim() !== "" && labels.length > 0);
	const failure = create.error ?? fromData.error;

	const close = (next: boolean) => {
		if (!next) setDrafted(null);
		onOpenChange(next);
	};

	const nameField: FieldConfig = {
		name: "name",
		type: "text",
		label: "Name",
		placeholder: from === "file" ? "The file's own name" : "AirRoutes",
		description:
			from === "file" ? undefined : "Letters, digits and _, with no spaces.",
		autoFocus: from !== "file",
		colSpan: 2,
	};
	const labelRows = (schema.data?.node_labels ?? []).filter((l) => l.count > 0);
	const fields: FieldConfig[] =
		from === "blank"
			? [
					nameField,
					{
						name: "description",
						type: "textarea",
						label: "Description",
						placeholder: "What this model describes",
						colSpan: 2,
					},
				]
			: from === "data"
				? [
						nameField,
						...(labelRows.length > 0
							? ([
									{
										name: "labels",
										type: "checkbox",
										label: "Labels to draft from",
										description:
											"Each label becomes a node type, its keys properties typed from a sample of their values, and the relationships between the labels edge types.",
										colSpan: 2,
										options: labelRows.map((l) => ({
											label: `${l.name} · ${l.count} nodes`,
											value: l.name,
										})),
									},
								] satisfies FieldConfig[])
							: []),
					]
				: from === "starter"
					? [
							{
								name: "starter",
								type: "radio",
								label: "Starter",
								colSpan: 2,
								options: (starters.data ?? []).map((st) => ({
									label: st.title,
									value: st.name,
									description: st.description,
								})),
							},
						]
					: [nameField];

	const submit = form.handleSubmit(() => {
		if (from === "data") {
			fromData.mutate({ name: name.trim(), labels }, { onSuccess: setDrafted });
			return;
		}
		const input =
			from === "blank"
				? { from, name: name.trim(), description }
				: from === "starter"
					? { from, starter }
					: {
							from: "file" as const,
							format: file?.format ?? "linkml",
							content: file?.content ?? "",
							types: picked.length > 0 ? picked : null,
							name: name.trim() || null,
						};
		create.mutate(input, {
			onSuccess: (model) => {
				onOpenChange(false);
				navigate(modelPaths.model(graph, model.name));
			},
		});
	});

	if (drafted)
		return (
			<Dialog open={open} onOpenChange={close}>
				<DialogContent className="sm:max-w-xl">
					<DialogHeader>
						<DialogTitle>
							Drafted {drafted.model.name} from the data
						</DialogTitle>
						<DialogDescription>
							Why each choice was made. Change any of it in the draft.
						</DialogDescription>
					</DialogHeader>
					<ul className="flex max-h-[50vh] flex-col gap-1 overflow-auto text-sm">
						{drafted.reasons.map((r) => (
							<li key={`${r.where}:${r.reason}`}>
								<span className="font-semibold">{r.where}</span> · {r.reason}
							</li>
						))}
					</ul>
					<DialogFooter>
						<Button
							onClick={() => {
								close(false);
								navigate(modelPaths.model(graph, drafted.model.name, "types"));
							}}
						>
							Open {drafted.model.name}
						</Button>
					</DialogFooter>
				</DialogContent>
			</Dialog>
		);

	return (
		<Dialog open={open} onOpenChange={close}>
			<DialogContent className="sm:max-w-xl">
				<Form {...form}>
					<form onSubmit={submit}>
						<FieldGroup>
							<DialogHeader>
								<DialogTitle>New model in {graph}</DialogTitle>
								<DialogDescription>
									It opens as a draft. Nothing is live until you publish v1.
								</DialogDescription>
							</DialogHeader>

							<ToggleGroup
								type="single"
								value={from}
								onValueChange={(v) => v && setFrom(v as From)}
								className="justify-start"
							>
								<ToggleGroupItem value="blank">Blank</ToggleGroupItem>
								<ToggleGroupItem value="starter">A starter</ToggleGroupItem>
								<ToggleGroupItem value="file">A file</ToggleGroupItem>
								<ToggleGroupItem value="data">From the data</ToggleGroupItem>
							</ToggleGroup>

							{from === "file" && (
								<div className="grid gap-1.5">
									<Label htmlFor="model-file">File</Label>
									<Input
										id="model-file"
										type="file"
										accept={ACCEPT}
										aria-describedby="model-file-hint"
										onChange={async (e) => {
											const chosen = e.target.files?.[0];
											setPicked([]);
											setClassCount(null);
											setFile(
												chosen
													? {
															content: await chosen.text(),
															format: formatOf(chosen.name),
														}
													: null,
											);
										}}
									/>
									<p
										id="model-file-hint"
										className="text-muted-foreground text-xs"
									>
										LinkML (.yaml) or an OWL / RDFS ontology such as schema.org
										(.ttl, .owl, .rdf, .jsonld, .nt). Classes become node types,
										subclasses extend their parent.
									</p>
								</div>
							)}

							{from === "data" && schema.isPending && <Spinner />}
							{from === "data" && schema.isError && (
								<p role="alert" className="text-destructive text-sm">
									{problemMessage(schema.error)}
								</p>
							)}
							{from === "data" &&
								schema.isSuccess &&
								labelRows.length === 0 && (
									<div className="grid gap-2 rounded-control border border-dashed p-3 text-sm">
										<p>
											This database holds no data yet. Start from a blank model,
											a starter or a file, or load data into it first.
										</p>
										<Button
											type="button"
											variant="outline"
											size="sm"
											className="justify-self-start"
											onClick={() => setFrom("blank")}
										>
											Start blank
										</Button>
									</div>
								)}

							<FormField.ObjectField
								key={from}
								control={form.control}
								name="model"
								fields={fields}
								labelPosition="top"
								columns={2}
							/>

							{from === "file" && file?.format === "owl" && (
								<OntologyPicker
									graph={graph}
									content={file.content}
									picked={picked}
									onPick={setPicked}
									onClasses={setClassCount}
								/>
							)}

							{failure && (
								<p role="alert" className="text-destructive text-sm">
									{problemMessage(failure)}
								</p>
							)}

							<DialogFooter>
								<Button
									type="button"
									variant="outline"
									onClick={() => close(false)}
								>
									Cancel
								</Button>
								<Button
									type="submit"
									disabled={!ready || create.isPending || fromData.isPending}
								>
									Create draft
								</Button>
							</DialogFooter>
						</FieldGroup>
					</form>
				</Form>
			</DialogContent>
		</Dialog>
	);
}
