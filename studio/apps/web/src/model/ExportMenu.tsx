/**
 * Export a model: LinkML, which carries everything and imports back to the
 * same version, or OWL and SHACL, each in Turtle, JSON-LD or RDF/XML. The
 * engine writes the active version, else the draft.
 *
 * ```tsx
 * <ExportMenu graph="airways" model="AirRoutes" />
 * ```
 */
import {
	Button,
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuLabel,
	DropdownMenuSeparator,
	DropdownMenuSub,
	DropdownMenuSubContent,
	DropdownMenuSubTrigger,
	DropdownMenuTrigger,
} from "@invana/ui";
import { ChevronDown, Download } from "lucide-react";
import { downloadModel, type ExportSyntax } from "./queries";

const SYNTAXES: [ExportSyntax, string][] = [
	["turtle", "Turtle"],
	["json-ld", "JSON-LD"],
	["rdf-xml", "RDF/XML"],
];

const RDF_FORMATS = [
	{
		format: "owl",
		title: "OWL",
		hint: "classes and properties; the database mapping stays behind",
	},
	{ format: "shacl", title: "SHACL", hint: "the shapes the data is held to" },
] as const;

export function ExportMenu({ graph, model }: { graph: string; model: string }) {
	return (
		<DropdownMenu>
			<DropdownMenuTrigger asChild>
				<Button variant="ghost" size="sm">
					<Download /> Export <ChevronDown />
				</Button>
			</DropdownMenuTrigger>
			<DropdownMenuContent align="end" className="w-72">
				<DropdownMenuLabel>
					The active version, else the draft
				</DropdownMenuLabel>
				<DropdownMenuItem
					onSelect={() => void downloadModel(graph, model, "linkml")}
				>
					<span className="flex flex-col">
						<span>LinkML</span>
						<span className="text-muted-foreground text-xs">
							everything; imports back to the same version
						</span>
					</span>
				</DropdownMenuItem>
				<DropdownMenuSeparator />
				{RDF_FORMATS.map(({ format, title, hint }) => (
					<DropdownMenuSub key={format}>
						<DropdownMenuSubTrigger>
							<span className="flex flex-col">
								<span>{title}</span>
								<span className="text-muted-foreground text-xs">{hint}</span>
							</span>
						</DropdownMenuSubTrigger>
						<DropdownMenuSubContent>
							{SYNTAXES.map(([syntax, label]) => (
								<DropdownMenuItem
									key={syntax}
									onSelect={() =>
										void downloadModel(graph, model, format, syntax)
									}
								>
									{label}
								</DropdownMenuItem>
							))}
						</DropdownMenuSubContent>
					</DropdownMenuSub>
				))}
			</DropdownMenuContent>
		</DropdownMenu>
	);
}
