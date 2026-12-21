/**
 * New model: start blank, from a starter, from a file, or from the data (pick
 * labels; the engine drafts types from them, and Studio opens the page *Drafted
 * from the data*, which says why for each choice). A file is LinkML
 * (`.yaml`) or an OWL / RDFS ontology, its format from its extension; an
 * ontology's classes are picked first (`OntologyPicker`). Each opens as a
 * draft (v1), so nothing is live until it is published.
 */

import {
	Checkbox,
	type FieldConfig,
	FieldGroup,
	type FieldValues,
	FileDrop,
	Form,
	FormField,
	Label,
	PaletteSlotPicker,
	RadioCardGroup,
	RadioCardGroupItem,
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
	Spinner,
} from "@invana/ui";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { ProblemAlert } from "@/app/ProblemAlert";
import { freeHue, hueSlots } from "./hues";
import { MAX_UNPICKED, OntologyPicker } from "./OntologyPicker";
import { modelPaths } from "./paths";
import {
	type ImportFormat,
	useCreateModel,
	useDraftFromData,
	useGlobalModel,
	useModels,
	useSetModelHue,
	useStarters,
} from "./queries";

type From = "blank" | "starter" | "file" | "data";

/** The files a model imports from; the format is read from the extension. */
const ACCEPT = ".yaml,.yml,.ttl,.owl,.rdf,.xml,.jsonld,.nt";
const MAX_FILE_BYTES = 20_000_000;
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
	const setHue = useSetModelHue(graph);
	const models = useModels(graph).data ?? [];
	// The colour a new model takes: the free slot until one is picked.
	const [hue, setPickedHue] = useState<number | null>(null);
	const colour = hue ?? freeHue(models);
	const fromData = useDraftFromData(graph);
	const starters = useStarters(graph);
	// The labels no model declares: the same list the tree's "Not in a model" shows.
	const global = useGlobalModel(graph);
	const [from, setFrom] = useState<From>(start);
	const form = useForm<FieldValues>({
		defaultValues: { model: { name: "", description: "" } },
	});
	const { name, description } = form.watch("model") as {
		name: string;
		description: string;
	};
	const [starter, setStarter] = useState("");
	const [labels, setLabels] = useState<string[]>([]);
	const [chosen, setChosen] = useState<File | null>(null);
	const [file, setFile] = useState<{
		content: string;
		format: ImportFormat;
	} | null>(null);
	const [picked, setPicked] = useState<string[]>([]);
	const [classCount, setClassCount] = useState<number | null>(null);

	// A picked file is read whole; its format comes from its extension, and what was picked from the
	// last file no longer applies.
	useEffect(() => {
		setPicked([]);
		setClassCount(null);
		if (!chosen) {
			setFile(null);
			return;
		}
		let current = true;
		chosen.text().then((content) => {
			if (current) setFile({ content, format: formatOf(chosen.name) });
		});
		return () => {
			current = false;
		};
	}, [chosen]);

	const labelRows = global.data?.undeclared ?? [];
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

	const close = onOpenChange;

	const fields: FieldConfig[] = [
		{
			name: "name",
			type: "text",
			label: "Name",
			placeholder: from === "file" ? "The file's own name" : "Name the model",
			autoFocus: from !== "file",
		},
		// Only a blank model takes a description; the other ways in name and describe it themselves.
		...(from === "blank"
			? ([
					{
						name: "description",
						type: "text",
						label: "Description",
						placeholder: "What this model describes",
					},
				] satisfies FieldConfig[])
			: []),
	];

	const submit = form.handleSubmit(() => {
		if (from === "data") {
			fromData.mutate(
				{ name: name.trim(), labels },
				{
					onSuccess: (drafted) => {
						if (drafted.model.hue !== colour)
							setHue.mutate({ model: drafted.model.name, hue: colour });
						onOpenChange(false);
						navigate(modelPaths.drafted(graph, drafted.model.name));
					},
				},
			);
			return;
		}
		const input =
			from === "blank"
				? { from, name: name.trim(), description, hue: colour }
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
				if (model.hue !== colour)
					setHue.mutate({ model: model.name, hue: colour });
				onOpenChange(false);
				navigate(modelPaths.model(graph, model.name));
			},
		});
	});

	return (
		<Dialog open={open} onOpenChange={close}>
			<DialogContent className="sm:max-w-205">
				<Form {...form}>
					<form onSubmit={submit}>
						<FieldGroup>
							<DialogHeader>
								<DialogTitle>New model in {graph}</DialogTitle>
								<DialogDescription>
									It opens as a draft. Nothing is live until you publish v1.
								</DialogDescription>
							</DialogHeader>

							<DialogBody className="flex flex-col gap-4">
								{from !== "starter" && (
									<FormField.ObjectField
										key={from}
										control={form.control}
										name="model"
										fields={fields}
										labelPosition="top"
										columns={2}
									/>
								)}

								<div className="flex flex-col gap-2">
									<Label id="new-model-colour">Colour</Label>
									<div className="flex flex-wrap items-center gap-3">
										<PaletteSlotPicker
											slots={hueSlots(models)}
											value={colour}
											onChange={setPickedHue}
											label="Colour"
										/>
										<span className="text-sm text-muted-foreground">
											{hue === null ? `Colour ${colour} is free. ` : ""}Faded
											ones are in use (hover names the model). Change it later
											from the model's page.
										</span>
									</div>
								</div>

								<div className="flex flex-col gap-2">
									<Label>Start from</Label>
									<RadioCardGroup
										value={from}
										onValueChange={(v) => setFrom(v as From)}
										columns={4}
										aria-label="Start from"
									>
										<RadioCardGroupItem
											value="blank"
											title="Blank"
											description="An empty draft; add types by hand."
										/>
										<RadioCardGroupItem
											value="file"
											title="A file"
											description="LinkML, or an OWL / RDFS ontology such as schema.org; classes become types."
										/>
										<RadioCardGroupItem
											value="starter"
											title="A starter"
											description="Copy one of the bundled models, then edit it."
										/>
										<RadioCardGroupItem
											value="data"
											title="From the data"
											description={`Read labels and relationships from ${graph} and draft the types.`}
										/>
									</RadioCardGroup>
								</div>

								{from === "starter" && (
									<RadioCardGroup
										value={starter}
										onValueChange={setStarter}
										columns={4}
										aria-label="Starter"
									>
										{(starters.data ?? []).map((st) => (
											<RadioCardGroupItem
												key={st.name}
												value={st.name}
												title={st.title}
												description={st.description}
											/>
										))}
									</RadioCardGroup>
								)}

								{from === "file" && !chosen && (
									<FileDrop
										accept={ACCEPT}
										maxBytes={MAX_FILE_BYTES}
										onFiles={(files) => setChosen(files[0] ?? null)}
										className="min-h-32"
									>
										<span className="flex flex-col items-center gap-1 text-sm">
											<span className="font-semibold">
												Drop a file, or choose one
											</span>
											<span className="text-muted-foreground">
												LinkML <code className="font-mono">.yaml .yml</code> ·
												OWL or RDFS{" "}
												<code className="font-mono">
													.ttl .owl .rdf .xml .jsonld .nt
												</code>{" "}
												· up to 20 million characters
											</span>
											<span className="text-muted-foreground">
												The engine reads the file's text; it never fetches a
												link inside it.
											</span>
										</span>
									</FileDrop>
								)}
								{from === "file" && chosen && (
									<div className="flex items-center gap-3 rounded-control border bg-card px-3 py-2 text-sm">
										<span className="font-mono">{chosen.name}</span>
										<span className="text-muted-foreground">
											{file?.format === "owl" ? "OWL / RDFS" : "LinkML"} · read
											as a dry run · nothing created yet
										</span>
										<Button
											type="button"
											variant="ghost"
											size="sm"
											className="ml-auto"
											onClick={() => setChosen(null)}
										>
											Choose another file
										</Button>
									</div>
								)}
								{from === "file" && file?.format === "owl" && (
									<OntologyPicker
										graph={graph}
										content={file.content}
										picked={picked}
										onPick={setPicked}
										onClasses={setClassCount}
									/>
								)}

								{from === "data" && global.isPending && <Spinner />}
								{from === "data" && global.isError && (
									<ProblemAlert error={global.error} />
								)}
								{from === "data" &&
									global.isSuccess &&
									labelRows.length === 0 && (
										<div className="grid gap-2 rounded-control border border-dashed p-3 text-sm">
											<p>
												Every label in this database is already in a model, or
												it holds no data yet. Start from a blank model, a
												starter or a file, or load data into it first.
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
								{from === "data" && labelRows.length > 0 && (
									<fieldset className="flex flex-col gap-3 rounded-control border bg-card p-3">
										<legend className="sr-only">Labels to read</legend>
										<div className="flex items-baseline gap-3 text-sm">
											<span className="font-semibold">
												Labels to read from {graph}
											</span>
											<span className="text-muted-foreground text-xs">
												not yet in any model · {labels.length} of{" "}
												{labelRows.length} picked
											</span>
										</div>
										<div className="grid grid-cols-2 gap-x-6 gap-y-2">
											{labelRows.map((l) => (
												<div
													key={l.label}
													className="flex items-center gap-2 text-sm"
												>
													<Checkbox
														id={`label-${l.label}`}
														checked={labels.includes(l.label)}
														onCheckedChange={(on) =>
															setLabels(
																on === true
																	? [...labels, l.label]
																	: labels.filter((x) => x !== l.label),
															)
														}
													/>
													<Label
														htmlFor={`label-${l.label}`}
														className="font-mono font-normal"
													>
														{l.label}
													</Label>
													<span className="ml-auto text-muted-foreground text-xs">
														{l.count.toLocaleString()} nodes
													</span>
												</div>
											))}
										</div>
										<p className="text-muted-foreground text-xs">
											Reads up to 2,000 records a label to infer ranges and
											keys. Relationship types between picked labels come along.
										</p>
									</fieldset>
								)}

								{failure && <ProblemAlert error={failure} />}
							</DialogBody>

							<DialogFooter>
								{from === "file" && file?.format === "owl" && (
									<span className="mr-auto text-muted-foreground text-xs">
										Same file and same pick, same draft. Nothing reaches the
										database until you publish.
									</span>
								)}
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
									{from === "data" ? "Draft from the data" : "Create draft"}
								</Button>
							</DialogFooter>
						</FieldGroup>
					</form>
				</Form>
			</DialogContent>
		</Dialog>
	);
}
