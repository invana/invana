/**
 * Export a model: LinkML, which carries everything and imports back to the
 * same version, or OWL and SHACL, each in Turtle, JSON-LD or RDF/XML. The
 * engine writes the active version, else the draft; the menu says which, and
 * names the file each choice downloads.
 *
 * ```tsx
 * <ExportMenu graph="airways" model="AirRoutes" active={1} draft={2} />
 * ```
 */
import {
	Button,
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuLabel,
	DropdownMenuSeparator,
	DropdownMenuTrigger,
	SegmentedControl,
} from "@invana/ui";
import { ChevronDown, Download } from "lucide-react";
import { useState } from "react";
import { downloadModel, type ExportSyntax } from "./queries";

const SYNTAXES: { value: ExportSyntax; label: string; suffix: string }[] = [
	{ value: "turtle", label: "Turtle", suffix: "ttl" },
	{ value: "json-ld", label: "JSON-LD", suffix: "jsonld" },
	{ value: "rdf-xml", label: "RDF/XML", suffix: "rdf" },
];

const FORMATS = [
	{
		format: "linkml",
		title: "LinkML",
		hint: "Everything, the database mapping included; imports back to the same version.",
	},
	{
		format: "owl",
		title: "OWL",
		hint: "Classes and properties; the database mapping, keys and edge properties stay behind.",
	},
	{
		format: "shacl",
		title: "SHACL",
		hint: "The shapes the data is held to: keys, required properties and ranges.",
	},
] as const;

export function ExportMenu({
	graph,
	model,
	active,
	draft,
	className,
}: {
	graph: string;
	model: string;
	/** The active version, which the engine exports; else the draft. */
	active: number | null;
	draft: number | null;
	className?: string;
}) {
	const [syntax, setSyntax] = useState<ExportSyntax>("turtle");
	const version = active ?? draft;
	const suffix = SYNTAXES.find((s) => s.value === syntax)?.suffix ?? "ttl";
	// The engine names the file `{model}-v{n}.yaml`, `….ttl`, `….shacl.ttl`.
	const file = (format: (typeof FORMATS)[number]["format"]) =>
		`${model}-v${version}.${format === "linkml" ? "yaml" : format === "shacl" ? `shacl.${suffix}` : suffix}`;
	return (
		<DropdownMenu>
			<DropdownMenuTrigger asChild>
				<Button variant="ghost" size="sm" className={className}>
					<Download /> Export <ChevronDown />
				</Button>
			</DropdownMenuTrigger>
			<DropdownMenuContent align="end" className="w-[360px]">
				<DropdownMenuLabel className="font-normal text-muted-foreground text-xs">
					{active !== null
						? `v${active} active · the version that is live`
						: `v${draft} draft · nothing is live yet`}
				</DropdownMenuLabel>
				{FORMATS.map(({ format, title, hint }) => (
					<DropdownMenuItem
						key={format}
						onSelect={() =>
							void downloadModel(
								graph,
								model,
								format,
								format === "linkml" ? undefined : syntax,
							)
						}
					>
						<span className="flex min-w-0 flex-1 flex-col gap-0.5">
							<span className="flex items-baseline justify-between gap-3">
								<span className="font-semibold">{title}</span>
								<span className="font-mono text-muted-foreground text-xs">
									{file(format)}
								</span>
							</span>
							<span className="whitespace-normal text-muted-foreground text-sm">
								{hint}
							</span>
						</span>
					</DropdownMenuItem>
				))}
				<DropdownMenuSeparator />
				<div className="flex items-center justify-between gap-3 px-2 py-1.5">
					<span className="text-muted-foreground text-xs">
						OWL and SHACL as
					</span>
					<SegmentedControl
						size="xs"
						aria-label="Syntax for OWL and SHACL"
						options={SYNTAXES.map(({ value, label }) => ({ value, label }))}
						value={syntax}
						onValueChange={(v) => setSyntax(v as ExportSyntax)}
					/>
				</div>
			</DropdownMenuContent>
		</DropdownMenu>
	);
}
