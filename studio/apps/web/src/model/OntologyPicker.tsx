/**
 * Picking an ontology's classes before importing it. The engine lists the
 * file's classes (a dry run with an empty pick); the person filters and ticks
 * them; Preview asks the engine what the draft would hold — the types picked or
 * pulled in, what needs a key, what was skipped — and nothing is created until
 * the dialog's Create draft.
 *
 * ```tsx
 * <OntologyPicker graph="airways" content={text} picked={picked} onPick={setPicked} />
 * ```
 */

import { Checkbox, Label } from "@invana/forms";
import {
	Accordion,
	AccordionContent,
	AccordionItem,
	AccordionTrigger,
	Badge,
	Button,
	SearchInput,
	Spinner,
} from "@invana/ui";
import { useEffect, useMemo, useState } from "react";
import { ProblemAlert } from "@/app/ProblemAlert";
import { type ImportPreview, useImportPreview } from "./queries";

/** The most classes the list shows at once; the filter narrows the rest. */
const SHOWN = 200;
/** Above this many classes the engine needs a pick. */
export const MAX_UNPICKED = 500;

type Note = NonNullable<ImportPreview["report"]["notes"]>["items"][number];
const items = (list?: { items: Note[] }) => list?.items ?? [];

function NoteSection({
	value,
	title,
	notes,
	tone = "info",
}: {
	value: string;
	title: string;
	notes: Note[];
	tone?: "info" | "warning";
}) {
	if (notes.length === 0) return null;
	return (
		<AccordionItem value={value}>
			<AccordionTrigger>
				<span className="flex items-center gap-2">
					{title}{" "}
					<Badge tone={tone} variant="soft" size="sm">
						{notes.length}
					</Badge>
				</span>
			</AccordionTrigger>
			<AccordionContent>
				<ul className="flex max-h-40 flex-col gap-1 overflow-auto text-sm">
					{notes.map((n) => (
						<li key={`${n.subject}:${n.kind}:${n.message}`}>
							<span className="font-semibold">{n.subject}</span> · {n.message}
						</li>
					))}
				</ul>
			</AccordionContent>
		</AccordionItem>
	);
}

export function OntologyPicker({
	graph,
	content,
	picked,
	onPick,
	onClasses,
}: {
	graph: string;
	content: string;
	picked: string[];
	onPick: (picked: string[]) => void;
	/** How many classes the file declares, once the engine has read it. */
	onClasses: (count: number) => void;
}) {
	const listing = useImportPreview(graph);
	const preview = useImportPreview(graph);
	const [q, setQ] = useState("");
	const list = listing.mutate;
	const resetPreview = preview.reset;

	useEffect(() => {
		resetPreview();
		list(
			{ format: "owl", content, types: [] },
			{ onSuccess: (out) => onClasses(out.report.classes.length) },
		);
	}, [content, list, resetPreview, onClasses]);

	const classes = listing.data?.report.classes ?? [];
	const shown = useMemo(() => {
		const needle = q.trim().toLowerCase();
		return classes
			.filter((c) => !needle || c.toLowerCase().includes(needle))
			.slice(0, SHOWN);
	}, [classes, q]);
	const report = preview.data?.report;
	const draft = preview.data?.draft;

	if (listing.isPending) return <Spinner />;
	if (listing.error) return <ProblemAlert error={listing.error} />;

	return (
		<div className="grid gap-4 sm:grid-cols-2">
			<section
				aria-label="Types to bring"
				className="grid content-start gap-3 rounded-control border bg-card p-3"
			>
				<div className="flex items-baseline gap-3 text-sm">
					<span className="font-semibold">Types to bring</span>
					<span className="text-muted-foreground text-xs">
						{picked.length} picked of {classes.length} classes
						{picked.length === 0 && classes.length <= MAX_UNPICKED
							? " · none picked brings every one"
							: ""}
					</span>
				</div>
				{picked.length === 0 && classes.length > MAX_UNPICKED && (
					<p className="rounded-control border border-warning p-2 text-sm">
						{classes.length.toLocaleString()} classes is more than{" "}
						{MAX_UNPICKED}, so this file needs a pick. With none picked, a file
						of up to {MAX_UNPICKED} classes brings every class.
					</p>
				)}
				<SearchInput
					inputSize="sm"
					aria-label="Filter classes"
					placeholder="Filter classes"
					value={q}
					onChange={setQ}
					clearable
				/>
				<fieldset className="grid max-h-72 gap-1.5 overflow-auto">
					<legend className="sr-only">Classes</legend>
					{shown.map((c) => (
						<div key={c} className="flex items-center gap-2 text-sm">
							<Checkbox
								id={`class-${c}`}
								checked={picked.includes(c)}
								onCheckedChange={(on) =>
									onPick(
										on === true
											? [...picked, c]
											: picked.filter((x) => x !== c),
									)
								}
							/>
							<Label htmlFor={`class-${c}`} className="font-normal">
								{c}
							</Label>
						</div>
					))}
				</fieldset>
				<p className="text-muted-foreground text-xs">
					A picked type brings its parents and the classes its properties point
					at, one level deep, so its edge types have both ends. More than{" "}
					{MAX_UNPICKED} classes need a pick.
				</p>
			</section>
			<section
				aria-label="What the draft will hold"
				className="grid content-start gap-3 rounded-control border bg-card p-3"
			>
				<div className="flex items-center justify-between gap-2">
					<span className="font-semibold text-sm">
						What the draft will hold
					</span>
					<Button
						type="button"
						variant="outline"
						size="sm"
						disabled={
							preview.isPending ||
							(picked.length === 0 && classes.length > MAX_UNPICKED)
						}
						onClick={() =>
							preview.mutate({
								format: "owl",
								content,
								types: picked.length > 0 ? picked : null,
							})
						}
					>
						Preview the draft
					</Button>
				</div>
				{!draft && !preview.error && (
					<p className="text-muted-foreground text-sm">
						Preview the draft to see the types, edge types and properties it
						would hold.
					</p>
				)}
				{preview.error && <ProblemAlert error={preview.error} />}
				{draft && report && (
					<>
						<div className="grid grid-cols-3 gap-2">
							<Tile n={draft.node_types.length} label="node types" />
							<Tile n={draft.edge_types.length} label="edge types" />
							<Tile
								n={draft.node_types.reduce(
									(n, t) => n + t.properties.length,
									0,
								)}
								label="properties"
							/>
						</div>
						<Accordion type="multiple">
							<NoteSection
								value="types"
								title="Types"
								notes={items(report.types)}
							/>
							<NoteSection
								value="keys"
								title="Need a key before publish"
								tone="warning"
								notes={items(report.notes).filter((n) => n.kind === "no_key")}
							/>
							<NoteSection
								value="skipped"
								title="Skipped"
								notes={items(report.skipped)}
							/>
							<NoteSection
								value="notes"
								title="Notes"
								notes={items(report.notes).filter((n) => n.kind !== "no_key")}
							/>
						</Accordion>
					</>
				)}
			</section>
		</div>
	);
}

function Tile({ n, label }: { n: number; label: string }) {
	return (
		<div className="flex flex-col rounded-control border px-3 py-2">
			<span className="font-semibold text-lg">{n.toLocaleString()}</span>
			<span className="text-muted-foreground text-xs">{label}</span>
		</div>
	);
}
