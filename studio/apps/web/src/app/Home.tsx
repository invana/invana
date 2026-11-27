/**
 * Home: where a signed-in user starts. Everything on it is `GET /api/me/home`
 * or the Graphs list; Studio formats it and counts nothing. The design and its
 * rules are in `docs/docs/architecture/studio.md` › Home.
 *
 * | Column | Shows |
 * |---|---|
 * | left | Your Graphs: New Graph, a filter box, the Recent and All tabs |
 * | centre | the welcome, Continue (the one primary action), the Setup card, Activity |
 * | right | Recent boards, Open drafts |
 *
 * Activity is `changed` as one list with a kind filter and a Graph filter.
 */
import {
	Badge,
	Button,
	Card,
	CardContent,
	CardHeader,
	CardTitle,
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuTrigger,
	EmptyState,
	Eyebrow,
	Item,
	ItemContent,
	ItemDescription,
	ItemGroup,
	ItemMedia,
	ItemTitle,
	SearchInput,
	StatusDot,
	Tabs,
	TabsList,
	TabsTrigger,
} from "@invana/ui";
import { useAuth, useRole } from "@invana-studio/auth";
import {
	ArrowRight,
	Check,
	ChevronDown,
	Compass,
	Database,
	FileDiff,
	LayoutDashboard,
	type LucideIcon,
	Plus,
	RefreshCw,
	TriangleAlert,
	Upload,
} from "lucide-react";
import { type ReactNode, useState } from "react";
import { Link, useNavigate } from "react-router";
import { explorePaths } from "@/explore/paths";
import { counted } from "@/graphdata/format";
import {
	NEW_GRAPH_DISABLED_REASON,
	useNewGraphRoute,
} from "@/model/NewGraphDialog";
import { modelPaths } from "@/model/paths";
import { useGraphs } from "@/model/queries";
import { useSettingsRoute } from "@/settings/route";
import { ago } from "./ago";
import { PageTitle } from "./PageTitle";
import { placePath } from "./place";
import { type HomeInfo, useHome, useOpenGraph } from "./placeQueries";
import { SetupCard } from "./Setup";
import { askA, ErrorAlert, Loading } from "./states";

type HomeGraph = HomeInfo["graphs"][number];
type Change = HomeInfo["changed"][number];

const worldName = (w: { id: string | null; name: string }) =>
	w.id === null ? "Default" : w.name;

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

/** The one empty state for "no Graph to open", wherever Home has none. */
function NoGraphs() {
	const { canModel } = useRole();
	const newGraph = useNewGraphRoute();
	return (
		<EmptyState
			title="No Graphs yet"
			description={
				canModel
					? "A Graph is a name over a graph database. The ones you create, and their boards, will be here."
					: askA("modeller or an admin", "create a Graph")
			}
			actions={
				canModel ? (
					<Button onClick={newGraph.go}>
						<Plus />
						New Graph
					</Button>
				) : undefined
			}
		/>
	);
}

/** The database's last check as a dot on the icon's corner; nothing when it was never checked. */
function Reach({ reachable }: { reachable: boolean | null }) {
	if (reachable === null) return null;
	return (
		<StatusDot
			size="md"
			tone={reachable ? "success" : "warning"}
			label={reachable ? "Connected" : "Can’t reach the database"}
			title={reachable ? "Connected" : "Can’t reach the database"}
			className="absolute -top-1 -right-1 ring-2 ring-background"
		/>
	);
}

/** One Graph in the left column: opens in its place, or in Explore when it has none. */
function GraphRow({
	name,
	kind,
	home,
	tab,
}: {
	name: string;
	kind: string;
	home: HomeGraph | undefined;
	tab: "recent" | "all";
}) {
	const openGraph = useOpenGraph();
	const where = home ? `Opens in ${home.place.label}` : "Opens in Explore";
	const row = (
		<>
			<ItemMedia variant="icon" className="relative">
				<Database />
				{home && <Reach reachable={home.reachable} />}
			</ItemMedia>
			<ItemContent className="min-w-0 gap-0">
				<ItemTitle className="font-semibold">{name}</ItemTitle>
				<ItemDescription className="truncate text-sm">
					{kind}
					{tab === "recent" && home
						? ` · opened ${ago(home.place.visited_at)}`
						: ` · ${where}`}
				</ItemDescription>
			</ItemContent>
		</>
	);
	return home ? (
		<Item asChild size="sm" className="px-2">
			<Link to={placePath(name, home.place)}>{row}</Link>
		</Item>
	) : (
		<Item asChild size="sm" className="px-2">
			<button type="button" onClick={() => void openGraph(name)}>
				{row}
			</button>
		</Item>
	);
}

/** Your Graphs: New Graph, a filter box over every Graph, and the Recent and All tabs. */
function YourGraphs({ recent }: { recent: HomeGraph[] }) {
	const { canModel } = useRole();
	const newGraph = useNewGraphRoute();
	const graphs = useGraphs();
	const [tab, setTab] = useState<"recent" | "all">("recent");
	const [query, setQuery] = useState("");
	const known = new Map(recent.map((g) => [g.name, g]));
	const all = graphs.data ?? [];
	const needle = query.trim().toLowerCase();
	const shown = needle ? "all" : tab;
	const rows =
		shown === "recent"
			? recent.map((g) => ({ name: g.name, kind: g.connection_kind }))
			: all
					.filter((g) => g.name.toLowerCase().includes(needle))
					.map((g) => ({ name: g.name, kind: g.connection_kind }));
	return (
		<section className="flex flex-col gap-3">
			<div className="flex items-center gap-2">
				<h2 className="grow font-semibold text-base">Your Graphs</h2>
				<Button
					size="sm"
					disabled={!canModel}
					title={canModel ? undefined : NEW_GRAPH_DISABLED_REASON}
					onClick={newGraph.go}
				>
					<Plus />
					New Graph
				</Button>
			</div>
			<SearchInput
				value={query}
				onChange={setQuery}
				placeholder="Find a Graph"
				aria-label="Find a Graph"
				inputSize="sm"
			/>
			<Tabs value={shown} onValueChange={(t) => setTab(t as "recent" | "all")}>
				<TabsList className="w-full justify-start">
					<TabsTrigger value="recent">Recent</TabsTrigger>
					<TabsTrigger value="all">All</TabsTrigger>
				</TabsList>
			</Tabs>
			{graphs.isError && (
				<ErrorAlert error={graphs.error} title="Graphs didn't load" />
			)}
			{graphs.isSuccess && all.length === 0 && <NoGraphs />}
			{all.length > 0 && rows.length === 0 && (
				<p className="px-2 text-muted-foreground">
					{needle
						? `No Graph is named like “${query.trim()}”.`
						: "You haven’t opened a Graph yet. Open one from All."}
				</p>
			)}
			<ItemGroup>
				{rows.map((r) => (
					<GraphRow
						key={r.name}
						name={r.name}
						kind={r.kind}
						home={known.get(r.name)}
						tab={shown}
					/>
				))}
			</ItemGroup>
		</section>
	);
}

/** Where the reader was last: the one primary action; when its database is down, the way to fix that. */
function Continue({
	at,
	reachable,
}: {
	at: NonNullable<HomeInfo["continue"]>;
	reachable: boolean | null;
}) {
	const navigate = useNavigate();
	const settings = useSettingsRoute();
	const { graph, place } = at;
	const down = reachable === false;
	return (
		<Card className={down ? "border-warning" : "border-primary"}>
			<CardContent className="flex items-center gap-4">
				<span
					aria-hidden="true"
					className={`flex size-11 shrink-0 items-center justify-center rounded-md ${down ? "bg-warning/15 text-warning" : "bg-primary/15 text-primary"}`}
				>
					{down ? (
						<TriangleAlert className="size-5" />
					) : (
						<Compass className="size-5" />
					)}
				</span>
				<span className="flex min-w-0 grow flex-col gap-0.5">
					<Eyebrow>Continue where you left off</Eyebrow>
					<span className="truncate font-semibold text-base">
						{place.label}
					</span>
					{down ? (
						<span className="text-sm text-warning">
							{graph} can’t reach its database. Nothing can be read until it is
							back.
						</span>
					) : (
						<span className="text-muted-foreground text-sm">
							{graph} · World {worldName(place.world)} · {ago(place.visited_at)}
						</span>
					)}
				</span>
				{down ? (
					<Button variant="outline" onClick={() => settings.go("connections")}>
						Check the connection
					</Button>
				) : (
					<Button onClick={() => navigate(placePath(graph, place))}>
						Continue
						<ArrowRight />
					</Button>
				)}
			</CardContent>
		</Card>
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

const CHANGE: Record<Change["kind"], { icon: LucideIcon; className: string }> =
	{
		load: { icon: Check, className: "text-primary" },
		stale_boards: { icon: RefreshCw, className: "text-warning" },
		published: { icon: Upload, className: "text-info" },
	};

const KINDS: { label: string; kind: Change["kind"] | null }[] = [
	{ label: "All", kind: null },
	{ label: "Loads", kind: "load" },
	{ label: "Models", kind: "published" },
	{ label: "Boards", kind: "stale_boards" },
];

function ChangeRow({ c }: { c: Change }) {
	const { icon: Icon, className } = CHANGE[c.kind];
	return (
		<li className="flex items-start gap-3 px-3.5 py-3">
			<span
				aria-hidden="true"
				className={`flex size-7 shrink-0 items-center justify-center rounded-full bg-muted ${className}`}
			>
				<Icon className="size-4" />
			</span>
			<span className="flex min-w-0 grow flex-col gap-0.5">
				<span className="font-semibold">{c.title}</span>
				<span className="text-muted-foreground text-sm">
					{[c.graph, c.detail, ago(c.at)].filter(Boolean).join(" · ")}
				</span>
			</span>
			{c.kind === "stale_boards" && (
				<Button variant="outline" size="sm" asChild>
					<Link to={explorePaths.home(c.graph)}>
						<RefreshCw />
						Refresh them
					</Link>
				</Button>
			)}
		</li>
	);
}

/** What changed in each Graph since the reader's visit before the last one there: the engine's `changed`, one list. */
function Activity({ changed, down }: { changed: Change[]; down: string[] }) {
	const [kind, setKind] = useState<Change["kind"] | null>(null);
	const [graph, setGraph] = useState<string | null>(null);
	const names = [...new Set(changed.map((c) => c.graph))];
	const shown = changed.filter(
		(c) =>
			(kind === null || c.kind === kind) &&
			(graph === null || c.graph === graph),
	);
	return (
		<section className="flex flex-col gap-3">
			<div className="flex flex-wrap items-center gap-1">
				<h2 className="mr-3 font-semibold text-base">Activity</h2>
				{KINDS.map((k) => (
					<Button
						key={k.label}
						size="sm"
						variant={kind === k.kind ? "secondary" : "ghost"}
						aria-pressed={kind === k.kind}
						onClick={() => setKind(k.kind)}
					>
						{k.label}
					</Button>
				))}
				<span className="grow" />
				<DropdownMenu>
					<DropdownMenuTrigger asChild>
						<Button size="sm" variant="outline">
							<Database />
							{graph ?? "All Graphs"}
							<ChevronDown />
						</Button>
					</DropdownMenuTrigger>
					<DropdownMenuContent align="end">
						<DropdownMenuItem onSelect={() => setGraph(null)}>
							All Graphs
						</DropdownMenuItem>
						{names.map((n) => (
							<DropdownMenuItem key={n} onSelect={() => setGraph(n)}>
								{n}
							</DropdownMenuItem>
						))}
					</DropdownMenuContent>
				</DropdownMenu>
			</div>
			<p className="-mt-1.5 text-muted-foreground text-sm">
				What changed in each Graph since your last visit to it, newest first.
			</p>
			{down.length > 0 && (
				<p className="flex items-center gap-2 text-sm text-warning">
					<TriangleAlert aria-hidden="true" className="size-4 shrink-0" />
					{down.join(", ")} can’t reach {down.length === 1 ? "its" : "their"}{" "}
					database. Check the connection in Settings › Connections.
				</p>
			)}
			{changed.length === 0 ? (
				<EmptyState
					title="Nothing has changed since your last visits"
					description="Loads finished and models published in your Graphs will show here, with the boards they left stale."
				/>
			) : shown.length === 0 ? (
				<EmptyState
					title={`No ${kind === "load" ? "loads" : kind === "published" ? "models published" : "stale boards"} since your last visits`}
					description="Clear the filter to see the rest."
					actions={
						<Button
							variant="outline"
							onClick={() => {
								setKind(null);
								setGraph(null);
							}}
						>
							Show all
						</Button>
					}
				/>
			) : (
				<ul className="flex flex-col divide-y overflow-hidden rounded-md border bg-card">
					{shown.map((c) => (
						<ChangeRow key={`${c.kind}/${c.graph}/${c.title}/${c.at}`} c={c} />
					))}
				</ul>
			)}
		</section>
	);
}

export function Home() {
	const { user } = useAuth();
	const home = useHome();
	if (home.isPending) return <Loading />;
	if (home.isError)
		return (
			<div className="p-6">
				<ErrorAlert
					error={home.error}
					title="Home didn't load"
					onRetry={() => void home.refetch()}
				/>
			</div>
		);
	const data = home.data;
	const returning = data.returning;
	const down = data.graphs.filter((g) => g.reachable === false);
	const reach = data.continue
		? (data.graphs.find((g) => g.name === data.continue?.graph)?.reachable ??
			null)
		: null;
	return (
		<div className="flex h-full justify-center overflow-auto px-4 pt-10 pb-8 md:px-10">
			<div className="grid h-fit w-full max-w-[1560px] items-start gap-10 lg:grid-cols-[300px_minmax(0,1fr)_340px]">
				<div className="order-2 lg:order-1">
					<YourGraphs recent={data.graphs} />
				</div>
				<div className="order-1 flex flex-col gap-5 lg:order-2">
					<PageTitle
						title={
							returning
								? `Welcome back, ${user?.display_name}`
								: `Welcome, ${user?.display_name}`
						}
						lead={
							returning
								? "Pick up where you were. A Graph opens in the place you last used in it."
								: "Invana turns a graph database into a model that people and AI agents can ask, and answers only from what the model allows."
						}
					/>
					{returning && data.continue && (
						<Continue at={data.continue} reachable={reach} />
					)}
					<SetupCard />
					<Activity changed={data.changed} down={down.map((g) => g.name)} />
				</div>
				<div className="order-3 flex flex-col gap-5">
					{data.boards.length > 0 ? (
						<RecentBoards boards={data.boards} />
					) : (
						<section>
							<SectionTitle>Recent boards</SectionTitle>
							<p className="text-muted-foreground">
								The boards you open will be here.
							</p>
						</section>
					)}
					{data.drafts.length > 0 && <Drafts drafts={data.drafts} />}
				</div>
			</div>
		</div>
	);
}
