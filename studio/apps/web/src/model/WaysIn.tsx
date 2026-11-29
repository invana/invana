/**
 * Every way to bring a model and its data into a Graph, each naming what it
 * takes and what it gives (Studio › Pages › Guidance). One home for the
 * wording, read by the global model's **No models yet**, Loads' empty state
 * and **Bring in what you have**.
 *
 * | Export | Is |
 * |---|---|
 * | `MODEL_FILES` · `DATA_FILES` | the file formats, as people read them |
 * | `ModelWays` | the global model's four ways to a first model, the Later ways disabled with their reasons, and a link to Bring in what you have |
 * | `BringInDialog` | the two lanes, Model and Data, and the order: a model, Publish, then data. Each way opens the screen that does it; a way Studio does not do shows its CLI command |
 */
import {
	Badge,
	Button,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	Item,
	ItemContent,
	ItemDescription,
	ItemGroup,
	ItemMedia,
	ItemTitle,
} from "@invana/ui";
import {
	ChevronRight,
	Copy,
	Database,
	FileText,
	FolderOpen,
	Lock,
	type LucideIcon,
	Network,
	Package,
	Pencil,
	Plus,
	Table2,
	Upload,
} from "lucide-react";
import type { ReactNode } from "react";
import { useState } from "react";
import { useNavigate } from "react-router";
import { useSettingsRoute } from "@/settings/route";
import { NewModelDialog } from "./NewModelDialog";
import { modelPaths } from "./paths";
import { useGraph } from "./queries";

export const MODEL_FILES =
	"LinkML .yaml .yml · OWL or RDFS .ttl .owl .rdf .xml .jsonld .nt";
export const DATA_FILES = "CSV, JSON or JSON Lines";

type Start = "blank" | "starter" | "file" | "data";

/** Ways in that are planned and not built, each with why. */
const LATER = [
	{
		title: "SKOS code list",
		why: "A code list, not a model: it belongs with a property's allowed values.",
	},
	{
		title: "SHACL in",
		why: "Its shapes add rules to a model that exists, so it needs a merge into a draft.",
	},
	{
		title: "schema.org in one click · from a URL",
		why: "The browser would read the URL, and a server without CORS fails. Download the file and import it.",
	},
];

/** A way in: what it takes and what it gives, opening the screen that does it. */
function Way({
	icon: Icon,
	title,
	takes,
	gives,
	action,
	after,
	onSelect,
	children,
}: {
	icon: LucideIcon;
	title: string;
	takes: ReactNode;
	gives?: ReactNode;
	action?: string;
	after?: boolean;
	onSelect?: () => void;
	children?: ReactNode;
}) {
	const body = (
		<>
			<ItemMedia variant="icon">
				<Icon />
			</ItemMedia>
			<ItemContent className="min-w-0">
				<ItemTitle className="w-full">
					{title}
					{after && (
						<Badge variant="soft" tone="warning" size="xs">
							after Publish
						</Badge>
					)}
					{onSelect && (
						<span className="ml-auto flex shrink-0 items-center gap-1 font-normal text-info text-sm">
							{action}
							<ChevronRight className="size-4 text-muted-foreground" />
						</span>
					)}
				</ItemTitle>
				<ItemDescription className="line-clamp-none break-words text-pretty">
					<span className="text-foreground">Takes</span> {takes}
				</ItemDescription>
				{gives && (
					<ItemDescription className="line-clamp-none break-words text-pretty">
						<span className="text-foreground">You get</span> {gives}
					</ItemDescription>
				)}
				{children}
			</ItemContent>
		</>
	);
	return onSelect ? (
		<Item asChild variant="outline" size="sm">
			<button type="button" onClick={onSelect}>
				{body}
			</button>
		</Item>
	) : (
		<Item variant="outline" size="sm">
			{body}
		</Item>
	);
}

function Later({
	title,
	why,
	badge = true,
}: {
	title: string;
	why: string;
	/** Off where a heading already says "not built yet". */
	badge?: boolean;
}) {
	return (
		<Item
			variant="outline"
			size="sm"
			dim
			aria-disabled="true"
			className="border-dashed"
		>
			<ItemMedia>
				<Lock className="size-4 text-muted-foreground" />
			</ItemMedia>
			<ItemContent className="min-w-0">
				<ItemTitle>
					{title}
					{badge && (
						<Badge variant="soft" size="xs">
							Later
						</Badge>
					)}
				</ItemTitle>
				<ItemDescription className="line-clamp-none break-words text-pretty">
					{why}
				</ItemDescription>
			</ItemContent>
		</Item>
	);
}

/** A CLI command to copy, for a way Studio does not do. */
function Command({ text }: { text: string }) {
	const [copied, setCopied] = useState(false);
	return (
		<span className="mt-1 flex min-w-0 items-start gap-2">
			<code className="min-w-0 flex-1 overflow-x-auto whitespace-nowrap rounded-control border bg-background px-2 py-1 font-mono text-xs">
				{text}
			</code>
			<Button
				size="sm"
				variant="ghost"
				aria-label="Copy the command"
				onClick={() => {
					void navigator.clipboard?.writeText(text);
					setCopied(true);
				}}
			>
				<Copy /> {copied ? "Copied" : "Copy"}
			</Button>
		</span>
	);
}

function Lane({
	head,
	sub,
	children,
}: {
	head: string;
	sub: string;
	children: ReactNode;
}) {
	return (
		<section aria-label={head} className="flex min-w-0 flex-col gap-2">
			<div className="flex flex-col gap-0.5">
				<span className="font-semibold text-muted-foreground text-xs uppercase tracking-wide">
					{head}
				</span>
				<span className="text-muted-foreground text-sm">{sub}</span>
			</div>
			<ItemGroup className="gap-2">{children}</ItemGroup>
		</section>
	);
}

/**
 * Bring in what you have: a model first, then its data. The Model lane opens
 * New model on the way picked; the Data lane opens Loads' Upload or Add by
 * hand, or shows the CLI command for what Studio does not load.
 */
export function BringInDialog({
	graph,
	open,
	onOpenChange,
}: {
	graph: string;
	open: boolean;
	onOpenChange: (open: boolean) => void;
}) {
	const navigate = useNavigate();
	const settings = useSettingsRoute();
	const info = useGraph(graph).data;
	const [start, setStart] = useState<Start | null>(null);
	// Data lands in a published type: until one exists, each Data way says so.
	const after = info?.node_types === 0;
	const model = (way: Start) => () => {
		onOpenChange(false);
		setStart(way);
	};
	const loads = (opening: "upload" | "add") => () => {
		onOpenChange(false);
		navigate(`${modelPaths.loads(graph)}?open=${opening}`);
	};

	return (
		<>
			<Dialog open={open} onOpenChange={onOpenChange}>
				<DialogContent className="sm:max-w-5xl">
					<DialogHeader>
						<DialogTitle>Bring in what you have</DialogTitle>
						<DialogDescription>
							Pick what you already have: a model first, then its data.
						</DialogDescription>
					</DialogHeader>
					<div className="grid max-h-[70vh] grid-cols-1 gap-5 overflow-y-auto md:grid-cols-2">
						<Lane
							head="Model · the types you have"
							sub="Bring a schema, or draft one from the database. Nothing reaches the database until you publish."
						>
							<Way
								icon={FileText}
								title="A schema or ontology file"
								takes={`${MODEL_FILES}; schema.org's JSON-LD too`}
								gives="a model with a v1 draft; an OWL or RDFS file is previewed first, so you pick its classes"
								action="Import a file"
								onSelect={model("file")}
							/>
							<Way
								icon={Database}
								title="A graph database that already holds data"
								takes={`the labels and relationship types ${graph} holds, sampled`}
								gives="a v1 draft of their types, each with its reason; once published, drift shows in Health › Database"
								action="Draft from the data"
								onSelect={model("data")}
							/>
							<Way
								icon={Package}
								title="A starter model"
								takes="nothing"
								gives="a copy of a bundled model to edit as your own"
								action="From a starter"
								onSelect={model("starter")}
							/>
							{LATER.map((l) => (
								<Later key={l.title} {...l} />
							))}
						</Lane>
						<Lane
							head="Data · the records you have"
							sub="Data lands in a published type, so bring the model first. Each load is checked per row, previewed and can be undone."
						>
							<Way
								icon={Upload}
								title="Upload a file"
								takes={`${DATA_FILES}, into one type`}
								gives="a load: columns mapped to properties, a preview with refusals, then Write"
								action="Loads › Upload"
								after={after}
								onSelect={loads("upload")}
							/>
							<Way
								icon={Table2}
								title="A connection's dataset"
								takes="a SQL table or view, or a file in S3, from a source connection"
								gives="the same load, read from the source; nothing in the source changes. Studio uploads files only, so start it from the CLI"
								after={after}
							>
								<Command
									text={`invana loads create ${graph} CONNECTION:DATASET --model MODEL --type TYPE`}
								/>
								<Button
									variant="link"
									size="sm"
									className="self-start px-0"
									onClick={() => {
										onOpenChange(false);
										settings.go("connections");
									}}
								>
									Add a source in Settings › Connections
								</Button>
							</Way>
							<Way
								icon={Network}
								title={`Data already in ${graph}`}
								takes="no load: the records are already in the graph database"
								gives="Draft from the data gives its labels types; once published, Records lists them"
								action="Draft from the data"
								onSelect={model("data")}
							/>
							<Way
								icon={FolderOpen}
								title="A folder of files, from the CLI"
								takes="one file per type, named <Type>.csv, .json or .jsonl"
								gives="one load per file, node types before edge types"
								after={after}
							>
								<Command
									text={`invana loads create ${graph} ./data --model MODEL`}
								/>
							</Way>
							<Way
								icon={Pencil}
								title="Records typed by hand"
								takes="a form per record, and a note"
								gives="an add load: preview, then Write; it can be undone"
								action="Add by hand"
								after={after}
								onSelect={loads("add")}
							/>
						</Lane>
					</div>
					<ol
						aria-label="The order"
						className="flex flex-wrap items-center gap-3 rounded-control border px-3 py-2 text-muted-foreground text-sm"
					>
						{[
							"Bring a model",
							"Publish",
							"Bring data (Loads)",
							"Ask a question",
						].map((step, i) => (
							<li key={step} className="flex items-center gap-2">
								{i > 0 && <span aria-hidden>→</span>}
								<span className="flex size-5 items-center justify-center rounded-full border text-xs">
									{i + 1}
								</span>
								{step}
							</li>
						))}
					</ol>
					<DialogFooter className="items-center">
						<span className="mr-auto text-muted-foreground text-sm">
							Opens the place that does it; nothing is created here.
						</span>
						<Button variant="outline" onClick={() => onOpenChange(false)}>
							Close
						</Button>
					</DialogFooter>
				</DialogContent>
			</Dialog>
			{start && (
				<NewModelDialog
					key={start}
					graph={graph}
					start={start}
					open
					onOpenChange={(next) => !next && setStart(null)}
				/>
			)}
		</>
	);
}

/**
 * The global model with no models: the four ways to a first model, each
 * naming what it takes, the Later ways disabled with why, and Bring in what
 * you have.
 */
export function ModelWays({ graph }: { graph: string }) {
	const [start, setStart] = useState<Start | null>(null);
	const [bringing, setBringing] = useState(false);
	const option = (
		way: Start,
		icon: LucideIcon,
		title: string,
		takes: string,
	) => (
		<Way
			icon={icon}
			title={title}
			takes={takes}
			onSelect={() => setStart(way)}
		/>
	);
	return (
		<section
			aria-label="No models yet"
			className="flex w-full max-w-3xl flex-col gap-4 rounded-md border bg-card p-6"
		>
			<div className="flex flex-col gap-1">
				<h2 className="font-semibold text-base">No models yet</h2>
				<p className="text-muted-foreground">
					A model names the node and edge types {graph} holds. Nothing is live
					until you publish it; the database is never changed.
				</p>
			</div>
			<ItemGroup className="grid grid-cols-1 gap-2 md:grid-cols-2">
				{option(
					"data",
					Database,
					"Draft from the data",
					`the labels and relationships ${graph} holds; types are drafted from them`,
				)}
				{option(
					"starter",
					Package,
					"From a starter",
					"nothing: a copy of a bundled model to edit",
				)}
				{option(
					"file",
					FileText,
					"Import a file",
					`${MODEL_FILES}, such as schema.org's JSON-LD; the format is read from the extension`,
				)}
				{option(
					"blank",
					Plus,
					"Blank model",
					"nothing: an empty draft; add types by hand",
				)}
			</ItemGroup>
			<div className="flex flex-col gap-2">
				<span className="font-semibold text-muted-foreground text-xs uppercase tracking-wide">
					Other ways in · not built yet
				</span>
				<ItemGroup className="grid grid-cols-1 gap-2 md:grid-cols-3">
					{LATER.map((l) => (
						<Later key={l.title} {...l} badge={false} />
					))}
				</ItemGroup>
			</div>
			<div className="flex justify-end">
				<Button variant="ghost" onClick={() => setBringing(true)}>
					<Upload /> Bring in what you have
				</Button>
			</div>
			{start && (
				<NewModelDialog
					key={start}
					graph={graph}
					start={start}
					open
					onOpenChange={(next) => !next && setStart(null)}
				/>
			)}
			<BringInDialog graph={graph} open={bringing} onOpenChange={setBringing} />
		</section>
	);
}
