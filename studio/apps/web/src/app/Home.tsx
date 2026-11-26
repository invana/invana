/**
 * Home: where a signed-in user starts. Everything on it is `GET /api/me/home`
 * or the Graphs list; Studio formats it and counts nothing.
 *
 * | Who | Left | Right |
 * |---|---|---|
 * | first login (`returning` false) | the start rows, then every Graph under Recent | the Setup card |
 * | a returning user | Continue (the one primary action), the start rows, Recent Graphs (each opening in its place, with its reachability), Recent boards | Open drafts, What changed since you left, the Setup card |
 *
 * | Start row | Who sees it | Does |
 * |---|---|---|
 * | Connect a database | admins, on first login | opens Settings › Add a connection, graph databases only; saving returns to New Graph with it chosen |
 * | New Graph | modellers and admins; disabled with its reason for an analyst | opens the New Graph modal (`?new-graph`) |
 * | Open a Graph | everyone; disabled with no Graphs | picks a Graph, opens it where the reader last was, or in Explore |
 * | Import a model | modellers and admins, on first login; disabled with "Create a Graph first" when there are none | opens New model on a file, in the Graph picked (asked only when there are several) |
 *
 * The Setup card names the four steps; how far along they are is the engine's to
 * say, and Studio shows none until it does.
 */
import {
	Badge,
	Button,
	Card,
	CardContent,
	CardDescription,
	CardHeader,
	CardTitle,
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuTrigger,
	Eyebrow,
	Item,
	ItemContent,
	ItemDescription,
	ItemGroup,
	ItemMedia,
	ItemTitle,
	StatusDot,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useAuth, useRole } from "@invana-studio/auth";
import {
	ArrowRight,
	Check,
	Compass,
	Database,
	FileDiff,
	Folder,
	Hexagon,
	Layers,
	LayoutDashboard,
	type LucideIcon,
	Plug,
	Plus,
	RefreshCw,
	Upload,
} from "lucide-react";
import { type ComponentProps, type ReactNode, useState } from "react";
import { Link, useNavigate } from "react-router";
import { explorePaths } from "@/explore/paths";
import { counted } from "@/graphdata/format";
import {
	NEW_GRAPH_DISABLED_REASON,
	useNewGraphRoute,
} from "@/model/NewGraphDialog";
import { NewModelDialog } from "@/model/NewModelDialog";
import { modelPaths } from "@/model/paths";
import { useGraphs } from "@/model/queries";
import { ago } from "./ago";
import { placePath } from "./place";
import { type HomeInfo, useHome, useOpenGraph } from "./placeQueries";

/** The four Setup steps, in order: a title and why it matters. */
const STEPS = [
	{
		key: "connect",
		title: "Connect a database",
		reason:
			"A Graph lives in a graph database. Connect Neo4j, Memgraph, ArcadeDB, JanusGraph or TinkerGraph.",
	},
	{
		key: "model",
		title: "Draft a model",
		reason:
			"A model names the node and edge types in the data. Draft one from what the database holds.",
	},
	{
		key: "publish",
		title: "Publish it",
		reason:
			"Publishing makes the model the Graph’s. Explore and the assistant read only published models.",
	},
	{
		key: "board",
		title: "Ask a question",
		reason:
			"Ask in plain words. The assistant lays out a board: a map, a table, figures.",
	},
];

type GraphChoice = { name: string; connection_kind: string };

function SectionTitle({
	children,
	aside,
}: {
	children: ReactNode;
	aside?: ReactNode;
}) {
	return (
		<div className="mb-2 flex items-baseline gap-2">
			<h2 className="font-semibold text-base">{children}</h2>
			{aside && <span className="text-muted-foreground text-sm">{aside}</span>}
		</div>
	);
}

/** One start row: an icon, what it does and a muted line under it. A button, so a menu can open from it. */
function StartRow({
	icon: Icon,
	label,
	hint,
	...button
}: ComponentProps<"button"> & {
	icon: LucideIcon;
	label: string;
	hint: string;
}) {
	return (
		<Item asChild size="sm" className="px-2">
			<button type="button" {...button}>
				<ItemMedia variant="icon">
					<Icon />
				</ItemMedia>
				<ItemContent className="gap-0">
					<ItemTitle className="font-semibold">{label}</ItemTitle>
					<ItemDescription className="text-sm">{hint}</ItemDescription>
				</ItemContent>
			</button>
		</Item>
	);
}

/** The Graphs to choose from, opened from a start row. */
function GraphMenu({
	graphs,
	onPick,
	children,
}: {
	graphs: GraphChoice[];
	onPick: (graph: string) => void;
	children: ReactNode;
}) {
	return (
		<DropdownMenu>
			<DropdownMenuTrigger asChild>{children}</DropdownMenuTrigger>
			<DropdownMenuContent align="start">
				{graphs.map((g) => (
					<DropdownMenuItem key={g.name} onSelect={() => onPick(g.name)}>
						<span className="flex-1">{g.name}</span>
						<span className="text-muted-foreground text-xs">
							{g.connection_kind}
						</span>
					</DropdownMenuItem>
				))}
			</DropdownMenuContent>
		</DropdownMenu>
	);
}

/** The start rows; a returning user sees New Graph and Open a Graph only. */
function Start({ returning = false }: { returning?: boolean }) {
	const { isAdmin, canModel } = useRole();
	const openGraph = useOpenGraph();
	const newGraph = useNewGraphRoute();
	const graphs = useGraphs();
	const list = graphs.data ?? [];
	const none = graphs.isSuccess && list.length === 0;
	const [importInto, setImportInto] = useState<string | null>(null);

	const open = (
		<StartRow
			icon={Folder}
			label="Open a Graph"
			hint={none ? "No Graphs yet" : "Everything you may use in this install"}
			disabled={list.length === 0}
		/>
	);
	const importRow = (
		<StartRow
			icon={Layers}
			label="Import a model"
			hint={none ? "Create a Graph first" : "From OWL, RDFS or LinkML"}
			disabled={list.length === 0}
			onClick={
				list.length === 1 ? () => setImportInto(list[0].name) : undefined
			}
		/>
	);

	return (
		<section>
			<SectionTitle>Start</SectionTitle>
			<ItemGroup>
				{isAdmin && !returning && (
					<StartRow
						icon={Plug}
						label="Connect a database"
						hint="Neo4j, Memgraph, ArcadeDB, JanusGraph or TinkerGraph"
						onClick={() => newGraph.addDatabase()}
					/>
				)}
				<StartRow
					icon={Plus}
					label="New Graph"
					hint={
						canModel
							? "Name a Graph over a graph database"
							: NEW_GRAPH_DISABLED_REASON
					}
					disabled={!canModel}
					onClick={newGraph.go}
				/>
				{list.length > 0 ? (
					<GraphMenu graphs={list} onPick={(g) => void openGraph(g)}>
						{open}
					</GraphMenu>
				) : (
					open
				)}
				{canModel &&
					!returning &&
					(list.length > 1 ? (
						<GraphMenu graphs={list} onPick={setImportInto}>
							{importRow}
						</GraphMenu>
					) : (
						importRow
					))}
			</ItemGroup>
			{importInto && (
				<NewModelDialog
					graph={importInto}
					open
					start="file"
					onOpenChange={(next) => !next && setImportInto(null)}
				/>
			)}
		</section>
	);
}

function Recent() {
	const graphs = useGraphs();
	return (
		<section>
			<SectionTitle>Recent</SectionTitle>
			{graphs.isError && (
				<p role="alert" className="text-destructive text-sm">
					{problemMessage(graphs.error)}
				</p>
			)}
			{graphs.isSuccess && graphs.data.length === 0 && (
				<p className="rounded-md border border-dashed p-4 text-muted-foreground">
					No Graphs yet. The ones you open, and their boards, will be here.
				</p>
			)}
			{graphs.isSuccess && graphs.data.length > 0 && (
				<ItemGroup>
					{graphs.data.map((g) => (
						<Item key={g.id} asChild size="sm" className="px-2">
							<Link to={explorePaths.home(g.name)}>
								<ItemMedia variant="icon">
									<Database />
								</ItemMedia>
								<ItemContent className="flex-row items-baseline gap-2">
									<ItemTitle className="font-semibold">{g.name}</ItemTitle>
									<ItemDescription className="text-sm">
										{g.connection_kind}
									</ItemDescription>
								</ItemContent>
							</Link>
						</Item>
					))}
				</ItemGroup>
			)}
		</section>
	);
}

function Setup() {
	return (
		<Card className="border-primary">
			<CardHeader>
				<CardTitle>Get started</CardTitle>
				<CardDescription>
					Progress arrives with the engine's Setup facts.
				</CardDescription>
			</CardHeader>
			<CardContent>
				<ol className="flex flex-col divide-y">
					{STEPS.map((s, i) => (
						<li key={s.key} className="flex items-start gap-2.5 py-2">
							<span
								aria-hidden="true"
								className="flex size-5 shrink-0 items-center justify-center rounded-full border-2 font-semibold text-muted-foreground text-xs"
							>
								{i + 1}
							</span>
							<span className="flex min-w-0 flex-col gap-1">
								<span className="font-semibold">{s.title}</span>
								<span className="text-muted-foreground text-sm">
									{s.reason}
								</span>
							</span>
						</li>
					))}
				</ol>
			</CardContent>
		</Card>
	);
}

type HomeGraph = HomeInfo["graphs"][number];

const worldName = (w: { id: string | null; name: string }) =>
	w.id === null ? "Default" : w.name;

/** Where the reader was last: the one primary action. */
function Continue({ at }: { at: NonNullable<HomeInfo["continue"]> }) {
	const navigate = useNavigate();
	const { graph, place } = at;
	return (
		<Card className="border-primary">
			<CardContent className="flex items-center gap-4">
				<span
					aria-hidden="true"
					className="flex size-11 shrink-0 items-center justify-center rounded-md bg-primary/15 text-primary"
				>
					<Compass className="size-5" />
				</span>
				<span className="flex min-w-0 grow flex-col gap-0.5">
					<Eyebrow>Continue where you left off</Eyebrow>
					<span className="truncate font-semibold text-base">
						{place.label}
					</span>
					<span className="text-muted-foreground text-sm">
						{graph} · World {worldName(place.world)} · {ago(place.visited_at)}
					</span>
				</span>
				<Button onClick={() => navigate(placePath(graph, place))}>
					Continue
					<ArrowRight />
				</Button>
			</CardContent>
		</Card>
	);
}

/** The database's last check; nothing when it was never checked. */
function Reach({ reachable }: { reachable: boolean | null }) {
	if (reachable === null) return null;
	return (
		<span
			className={`inline-flex items-center gap-1 text-sm ${reachable ? "text-primary" : "text-warning"}`}
		>
			<StatusDot tone={reachable ? "success" : "warning"} />
			{reachable ? "Connected" : "Can’t reach the database"}
		</span>
	);
}

function RecentGraph({ g }: { g: HomeGraph }) {
	return (
		<Item asChild size="sm" className="px-2">
			<Link to={placePath(g.name, g.place)}>
				<ItemMedia variant="icon">
					<Database />
				</ItemMedia>
				<ItemContent className="min-w-0 gap-0">
					<span className="flex items-center gap-2">
						<ItemTitle className="font-semibold">{g.name}</ItemTitle>
						<span className="text-muted-foreground text-sm">
							{g.connection_kind}
						</span>
						<Reach reachable={g.reachable} />
					</span>
					<ItemDescription className="truncate text-sm">
						Opens in {g.place.label}
					</ItemDescription>
					{g.reachable === false && (
						<span className="text-sm text-warning">
							{g.last_read_at ? `Last read ${ago(g.last_read_at)}. ` : ""}
							Check the connection in Settings › Connections.
						</span>
					)}
				</ItemContent>
				<span className="whitespace-nowrap text-muted-foreground text-sm">
					{ago(g.place.visited_at)}
				</span>
			</Link>
		</Item>
	);
}

function RecentGraphs({ graphs }: { graphs: HomeGraph[] }) {
	return (
		<section>
			<SectionTitle aside="opens in the place you last used">
				Recent Graphs
			</SectionTitle>
			<ItemGroup>
				{graphs.map((g) => (
					<RecentGraph key={g.name} g={g} />
				))}
			</ItemGroup>
		</section>
	);
}

function RecentBoards({ boards }: { boards: HomeInfo["boards"] }) {
	return (
		<section>
			<SectionTitle>Recent boards</SectionTitle>
			<ItemGroup>
				{boards.map((b) => (
					<Item key={b.id} asChild size="sm" className="px-2">
						<Link
							to={explorePaths.board(
								b.graph,
								b.id,
								b.world.id === null ? undefined : b.world.name,
							)}
						>
							<ItemMedia variant="icon">
								<LayoutDashboard />
							</ItemMedia>
							<ItemContent className="min-w-0">
								<ItemTitle className="truncate">{b.title}</ItemTitle>
							</ItemContent>
							<span className="whitespace-nowrap text-muted-foreground text-sm">
								{b.graph} · {worldName(b.world)}
							</span>
							<span className="w-20 text-right text-muted-foreground text-sm">
								{ago(b.read_at)}
							</span>
						</Link>
					</Item>
				))}
			</ItemGroup>
		</section>
	);
}

function Drafts({ drafts }: { drafts: HomeInfo["drafts"] }) {
	return (
		<Card>
			<CardHeader>
				<CardTitle>Open drafts</CardTitle>
			</CardHeader>
			<CardContent>
				<ItemGroup>
					{drafts.map((d) => (
						<Item
							key={`${d.graph}/${d.model}`}
							asChild
							size="sm"
							className="px-0"
						>
							<Link to={modelPaths.model(d.graph, d.model)}>
								<ItemMedia variant="icon">
									<FileDiff />
								</ItemMedia>
								<ItemContent className="gap-0">
									<ItemTitle>
										{d.model} · v{d.number} draft
									</ItemTitle>
									<ItemDescription className="text-sm">
										{[
											d.graph,
											counted(d.changes, "change"),
											d.edited_at && `edited ${ago(d.edited_at)}`,
										]
											.filter(Boolean)
											.join(" · ")}
									</ItemDescription>
								</ItemContent>
								<Badge variant="soft" tone="warning">
									Draft
								</Badge>
							</Link>
						</Item>
					))}
				</ItemGroup>
			</CardContent>
		</Card>
	);
}

const CHANGE: Record<
	HomeInfo["changed"][number]["kind"],
	{ icon: LucideIcon; className: string }
> = {
	load: { icon: Check, className: "text-primary" },
	stale_boards: { icon: RefreshCw, className: "text-warning" },
	published: { icon: Upload, className: "text-info" },
};

function Changed({ changed }: { changed: HomeInfo["changed"] }) {
	return (
		<Card>
			<CardHeader>
				<CardTitle>What changed since you left</CardTitle>
				<CardDescription>from the engine</CardDescription>
			</CardHeader>
			<CardContent>
				<ul className="flex flex-col divide-y">
					{changed.map((c) => {
						const { icon: Icon, className } = CHANGE[c.kind];
						return (
							<li
								key={`${c.kind}/${c.graph}/${c.title}/${c.at}`}
								className="flex items-start gap-2.5 py-1.5"
							>
								<Icon
									aria-hidden="true"
									className={`mt-0.5 size-4 shrink-0 ${className}`}
								/>
								<span className="flex min-w-0 flex-col">
									<span>{c.title}</span>
									<span className="text-muted-foreground text-sm">
										{[c.graph, c.detail, ago(c.at)].filter(Boolean).join(" · ")}
									</span>
								</span>
							</li>
						);
					})}
				</ul>
			</CardContent>
		</Card>
	);
}

function Page({
	title,
	lead,
	left,
	right,
}: {
	title: string;
	lead: string;
	left: ReactNode;
	right: ReactNode;
}) {
	return (
		<div className="flex h-full justify-center overflow-auto px-4 pt-14 pb-8 md:px-10">
			<div className="flex w-full max-w-6xl flex-col gap-7">
				<header className="flex flex-col gap-1.5">
					<div className="flex items-center gap-2.5">
						<Hexagon className="size-6 text-primary" aria-hidden="true" />
						<h1 className="text-heading">{title}</h1>
					</div>
					<p className="max-w-2xl text-muted-foreground">{lead}</p>
				</header>
				<div className="grid items-start gap-7 lg:grid-cols-[1.15fr_1fr] lg:gap-14">
					<div className="flex flex-col gap-7">{left}</div>
					<div className="flex flex-col gap-5">{right}</div>
				</div>
			</div>
		</div>
	);
}

export function Home() {
	const { user } = useAuth();
	const home = useHome();
	if (home.isPending) return null;
	const data = home.data;
	if (data?.returning)
		return (
			<Page
				title={`Welcome back, ${user?.display_name}`}
				lead="Pick up where you were. A Graph opens in the place you last used in it."
				left={
					<>
						{data.continue && <Continue at={data.continue} />}
						<Start returning />
						{data.graphs.length > 0 && <RecentGraphs graphs={data.graphs} />}
						{data.boards.length > 0 && <RecentBoards boards={data.boards} />}
					</>
				}
				right={
					<>
						{data.drafts.length > 0 && <Drafts drafts={data.drafts} />}
						{data.changed.length > 0 && <Changed changed={data.changed} />}
						<Setup />
					</>
				}
			/>
		);
	return (
		<Page
			title={`Welcome, ${user?.display_name}`}
			lead="Invana turns a graph database into a model that people and AI agents can ask, and answers only from what the model allows."
			left={
				<>
					<Start />
					<Recent />
				</>
			}
			right={<Setup />}
		/>
	);
}
