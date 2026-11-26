/**
 * New model: start blank, from a starter, from a file, or from the data (pick
 * labels; the engine drafts types from them and says why for each choice,
 * which this dialog shows once before opening the model). A file is LinkML
 * (`.yaml`) or an OWL / RDFS ontology, its format from its extension; an
 * ontology's classes are picked first (`OntologyPicker`). Each opens as a
 * draft (v1), so nothing is live until it is published.
 */
import { Checkbox, Input, Label, Textarea } from "@invana/forms";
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
import { type FormEvent, useState } from "react";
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
	const [name, setName] = useState("");
	const [description, setDescription] = useState("");
	const [starter, setStarter] = useState("");
	const [file, setFile] = useState<{
		content: string;
		format: ImportFormat;
	} | null>(null);
	const [picked, setPicked] = useState<string[]>([]);
	const [classCount, setClassCount] = useState<number | null>(null);
	const [labels, setLabels] = useState<string[]>([]);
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

	const submit = (event: FormEvent) => {
		event.preventDefault();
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
	};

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
				<form onSubmit={submit} className="flex flex-col gap-4">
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

					{(from === "blank" || from === "data") && (
						<div className="grid gap-3">
							<div className="grid gap-1.5">
								<Label htmlFor="model-name">Name</Label>
								<Input
									id="model-name"
									value={name}
									onChange={(e) => setName(e.target.value)}
									placeholder="AirRoutes"
									aria-describedby="model-name-hint"
									autoFocus
								/>
								<p
									id="model-name-hint"
									className="text-muted-foreground text-sm"
								>
									Letters, digits and _, with no spaces.
								</p>
							</div>
							{from === "blank" && (
								<div className="grid gap-1.5">
									<Label htmlFor="model-description">Description</Label>
									<Textarea
										id="model-description"
										value={description}
										onChange={(e) => setDescription(e.target.value)}
										placeholder="What this model describes"
									/>
								</div>
							)}
						</div>
					)}

					{from === "data" && (
						<fieldset className="grid max-h-64 gap-1.5 overflow-auto">
							<legend className="pb-1.5 text-sm">Labels to draft from</legend>
							{schema.isPending && <Spinner />}
							{schema.isError && (
								<p role="alert" className="text-destructive text-sm">
									{problemMessage(schema.error)}
								</p>
							)}
							{schema.isSuccess &&
								!schema.data.node_labels.some((l) => l.count > 0) && (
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
							{schema.data?.node_labels
								.filter((l) => l.count > 0)
								.map((l) => (
									<div key={l.name} className="flex items-center gap-2 text-sm">
										<Checkbox
											id={`label-${l.name}`}
											checked={labels.includes(l.name)}
											onCheckedChange={(on) =>
												setLabels((now) =>
													on === true
														? [...now, l.name]
														: now.filter((x) => x !== l.name),
												)
											}
										/>
										<Label htmlFor={`label-${l.name}`} className="flex-1">
											{l.name}
										</Label>
										<span className="text-muted-foreground">
											{l.count} nodes
										</span>
									</div>
								))}
							<p className="text-muted-foreground text-sm">
								Each label becomes a node type, its keys properties typed from a
								sample of their values, and the relationships between the labels
								edge types.
							</p>
						</fieldset>
					)}

					{from === "starter" && (
						<fieldset className="grid gap-2">
							<legend className="sr-only">Starter</legend>
							{starters.data?.map((s) => (
								<label
									key={s.name}
									className="flex cursor-pointer gap-3 rounded-control border p-3 has-[:checked]:border-primary has-[:checked]:bg-secondary"
								>
									<input
										type="radio"
										name="starter"
										value={s.name}
										checked={starter === s.name}
										onChange={() => setStarter(s.name)}
										className="accent-primary"
									/>
									<span className="flex flex-col gap-0.5">
										<span className="font-semibold">{s.title}</span>
										<span className="text-muted-foreground text-sm">
											{s.description}
										</span>
									</span>
								</label>
							))}
						</fieldset>
					)}

					{from === "file" && (
						<div className="grid gap-3">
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
									className="text-muted-foreground text-sm"
								>
									LinkML (.yaml) or an OWL / RDFS ontology such as schema.org
									(.ttl, .owl, .rdf, .jsonld, .nt). Classes become node types,
									subclasses extend their parent.
								</p>
							</div>
							<div className="grid gap-1.5">
								<Label htmlFor="model-file-name">Name</Label>
								<Input
									id="model-file-name"
									value={name}
									onChange={(e) => setName(e.target.value)}
									placeholder="The file's own name"
								/>
							</div>
							{file?.format === "owl" && (
								<OntologyPicker
									graph={graph}
									content={file.content}
									picked={picked}
									onPick={setPicked}
									onClasses={setClassCount}
								/>
							)}
						</div>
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
				</form>
			</DialogContent>
		</Dialog>
	);
}
