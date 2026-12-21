/**
 * The frame around every signed-in page, on `AppLayoutV2`, Settings over it.
 *
 * | Region | Holds |
 * |---|---|
 * | header | the product switcher (☰: Home, then Explore and Model on a Graph, then Agents and Access), Invana, the Graph picker, the World picker on Explore, and the trail (the open product, then the breadcrumb); ⌘K, loads running, Setup, the Assistant, last |
 * | mainSection | the page, in a `main` container: every page lays out by the main content's own width, never the window's |
 * | rightSection | the assistant (`AssistantPanel`): the built-in of Explore, Model, Access or Agents, the route's; ⌘J opens and closes it; dragged wider, the tree column and then the views column fold to keep the main content at `MIN_MAIN` (`room.ts`), and come back when it is narrowed or closed |
 * | leftNav · leftSection | the views column (every route names one) and the tree column, when the route names it; the account at the column's foot |
 * | footer | the open Graph's status bar (`StatusBar`) |
 * | above it all | the strip that says the engine can't be reached (`EngineBanner`); `Stale` ends the header's trail meanwhile (`StaleBadge`) |
 *
 * Inside a Graph it puts the reader's place as they move (`PlaceReporter`).
 *
 * A route names its left columns and its place in the breadcrumb through its
 * `handle`; each column is a hook named for the kit component it feeds:
 *
 *     {
 *       path: "/g/:graph/model",
 *       handle: { navVertical: useModelNavVertical, treeView: useModelTreeView },
 *       children: [{ path: "history", handle: { crumb: () => ["History"] }, … }],
 *     }
 *
 * The views column folds to its icon rail; ⌘B (Ctrl+B) flips it, and the choice
 * is kept for the next visit, and so is a tree column put away. The tree column is the layout's own: folded, a click
 * on a view opens it beside the rail, and the lit view again puts it away. The
 * assistant's state sits above the frame (`AssistantProvider`), so the panel
 * keeps its session and a streaming turn when the page, and the frame, change.
 */
import { AppLayoutV2 } from "@invana/themes";
import {
	Breadcrumb,
	BreadcrumbItem,
	BreadcrumbList,
	BreadcrumbPage,
	BreadcrumbSeparator,
	Button,
	DropdownMenu,
	DropdownMenuCheckboxItem,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuLabel,
	DropdownMenuSeparator,
	DropdownMenuTrigger,
	type NavVerticalProps,
	Separator,
	Tooltip,
	TooltipContent,
	TooltipTrigger,
	TreeView,
	type TreeViewProps,
} from "@invana/ui";
import {
	Bot,
	ChevronsUpDown,
	Menu,
	PanelLeftClose,
	PanelLeftOpen,
} from "lucide-react";
import { Fragment, useCallback, useEffect, useState } from "react";
import {
	Link,
	Outlet,
	type Params,
	useLocation,
	useMatches,
	useNavigate,
	useParams,
} from "react-router";
import { accessPaths } from "@/access/paths";
import { agentPaths } from "@/agents/paths";
import { AssistantPanel } from "@/assistant/AssistantPanel";
import { AssistantProvider, useAssistant } from "@/assistant/AssistantProvider";
import { useConnectorTitle } from "@/connections/queries";
import { NewGraphDialog } from "@/model/NewGraphDialog";
import { useGraphs } from "@/model/queries";
import { SettingsModal } from "@/settings/SettingsModal";
import { useCrumbNames } from "./crumbNames";
import { EngineBanner, StaleBadge } from "./Disconnected";
import { GraphSwitcher } from "./GraphSwitcher";
// import { InvanaMark } from "./InvanaMark"; — the header mark is commented out below
import { PlaceReporter } from "./placeQueries";
import {
	type AutoFolded,
	makeRoom,
	useAssistantWidth,
	useWidth,
	useWindowWidth,
} from "./room";
import { Search } from "./Search";
import { SetupChip } from "./Setup";
import { PageStatusProvider, RunningButton, StatusBar } from "./StatusBar";
import { useAccountNavItem } from "./UserMenu";

/** What a route may put in the shell. */
export interface ShellHandle {
	/** The views column, as `NavVertical` props. */
	navVertical?: () => NavVerticalProps;
	/** The tree column, as `TreeView` props. */
	treeView?: () => TreeViewProps;
	/** This route's crumbs after the product, read off its params. */
	crumb?: (params: Params) => string[];
}

const EXPANDED_KEY = "invana.shell.expanded";
const TREE_HIDDEN_KEY = "invana.shell.tree-hidden";

/** Whether the views column is open; kept per browser, open when nothing is stored. */
function useExpanded(): [boolean, (next: boolean) => void] {
	const [expanded, setState] = useState(() => {
		try {
			return localStorage.getItem(EXPANDED_KEY) !== "false";
		} catch {
			return true;
		}
	});
	const set = useCallback((next: boolean) => {
		setState(next);
		try {
			localStorage.setItem(EXPANDED_KEY, String(next));
		} catch {
			// A private window keeps it for this visit only.
		}
	}, []);
	useEffect(() => {
		const onKey = (e: KeyboardEvent) => {
			if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "b") {
				e.preventDefault();
				setState((now) => {
					try {
						localStorage.setItem(EXPANDED_KEY, String(!now));
					} catch {
						// As above.
					}
					return !now;
				});
			}
		};
		window.addEventListener("keydown", onKey);
		return () => window.removeEventListener("keydown", onKey);
	}, []);
	return [expanded, set];
}

/** Whether the tree column is put away on the open rail; kept per browser, shown when nothing is stored. */
function useTreeHidden(): [boolean, (next: boolean) => void] {
	const [hidden, setState] = useState(() => {
		try {
			return localStorage.getItem(TREE_HIDDEN_KEY) === "true";
		} catch {
			return false;
		}
	});
	const set = useCallback((next: boolean) => {
		setState(next);
		try {
			localStorage.setItem(TREE_HIDDEN_KEY, String(next));
		} catch {
			// A private window keeps it for this visit only.
		}
	}, []);
	return [hidden, set];
}

/** Home and the products, and which one the route is in; Explore and Model act on the open Graph, so they are listed only with one. */
function useProduct() {
	const { pathname } = useLocation();
	const { graph } = useParams();
	const navigate = useNavigate();
	const current = /^\/g\/[^/]+\/model/.test(pathname)
		? "model"
		: /^\/g\/[^/]+\/explore/.test(pathname)
			? "explore"
			: pathname.startsWith(agentPaths.agents())
				? "agents"
				: pathname.startsWith(accessPaths.home())
					? "access"
					: pathname === "/"
						? "home"
						: "";
	/** Always there: Home, and Agents and Access, which serve every Graph. */
	const always = [
		{
			value: "home",
			label: "Home",
			description: "Your Graphs and what changed in them",
		},
		{
			value: "agents",
			label: "Agents",
			description: "Your agents in every Graph, and every run",
		},
		{
			value: "access",
			label: "Access",
			description:
				"What your agents may see, change and call, and where it goes",
		},
	];
	/** Explore and Model act on the open Graph, so they exist only with one. */
	const inGraph = graph
		? [
				{
					value: "explore",
					label: "Explore",
					description: "Query and see the graph on boards",
				},
				{
					value: "model",
					label: "Model",
					description: "Shape the ontology: models, links, rules",
				},
			]
		: [];
	const options = [...always, ...inGraph];
	return {
		current,
		/** The product beside Invana; Home has none. */
		name:
			current === "home"
				? undefined
				: options.find((o) => o.value === current)?.label,
		always,
		inGraph,
		graph,
		open: (key: string) =>
			key === "home"
				? navigate("/")
				: key === "agents"
					? navigate(agentPaths.agents())
					: key === "access"
						? navigate(accessPaths.home())
						: graph && navigate(`/g/${graph}/${key}`),
	};
}

/** One product in the ☰ menu: its name over one line on what it is, ticked when open. */
function ProductItem({
	option,
	product,
}: {
	option: { value: string; label: string; description: string };
	product: ReturnType<typeof useProduct>;
}) {
	return (
		<DropdownMenuCheckboxItem
			checked={option.value === product.current}
			onSelect={() => product.open(option.value)}
		>
			<span className="flex flex-col">
				<span className="font-semibold">{option.label}</span>
				<span className="text-muted-foreground text-xs">
					{option.description}
				</span>
			</span>
		</DropdownMenuCheckboxItem>
	);
}

/** Home and the products behind ☰, the open one ticked. Its tooltip stays shut while the menu is open. */
function ProductSwitcher() {
	const product = useProduct();
	const titleOf = useConnectorTitle();
	const connectionKind = useGraphs().data?.find(
		(g) => g.name === product.graph,
	)?.connection_kind;
	const kind = connectionKind && titleOf(connectionKind);
	const [menuOpen, setMenuOpen] = useState(false);
	const [tipOpen, setTipOpen] = useState(false);
	return (
		<DropdownMenu open={menuOpen} onOpenChange={setMenuOpen}>
			<Tooltip open={tipOpen && !menuOpen} onOpenChange={setTipOpen}>
				<TooltipTrigger asChild>
					<DropdownMenuTrigger asChild>
						<Button
							variant="ghost"
							size="icon-sm"
							aria-label="Products"
							className="ml-px text-muted-foreground hover:text-foreground data-[state=open]:bg-accent data-[state=open]:text-foreground"
						>
							<Menu />
						</Button>
					</DropdownMenuTrigger>
				</TooltipTrigger>
				<TooltipContent>Products</TooltipContent>
			</Tooltip>
			<DropdownMenuContent align="start" className="w-72">
				{product.always.map((o) => (
					<ProductItem key={o.value} option={o} product={product} />
				))}
				<DropdownMenuSeparator />
				{product.graph ? (
					<>
						<DropdownMenuLabel className="font-normal text-muted-foreground text-xs">
							In {product.graph}
							{kind && ` · ${kind}`}
						</DropdownMenuLabel>
						{product.inGraph.map((o) => (
							<ProductItem key={o.value} option={o} product={product} />
						))}
					</>
				) : (
					<>
						<DropdownMenuLabel className="font-normal text-muted-foreground text-xs">
							Explore and Model open inside a Graph
						</DropdownMenuLabel>
						<DropdownMenuItem onSelect={() => product.open("home")}>
							<ChevronsUpDown className="text-muted-foreground" />
							Choose a Graph
						</DropdownMenuItem>
					</>
				)}
			</DropdownMenuContent>
		</DropdownMenu>
	);
}

/** The crumbs after the product: past three, the middle folds to … (first / … / last two). */
function fold(crumbs: string[]): string[] {
	return crumbs.length > 3 ? [crumbs[0], "…", ...crumbs.slice(-2)] : crumbs;
}

/** ☰, Invana (a plain link to Home), the Graph, then the trail (product first), the World on Explore only; a rule between Invana, the Graph and the trail. */
function HeaderLeft({ crumbs }: { crumbs: string[] }) {
	const product = useProduct();
	const { graph } = useParams();
	const trail = [
		...(product.name ? [product.name] : []),
		...fold(crumbs.filter((c) => c !== product.name && c !== graph)),
	];
	return (
		<div className="flex min-w-0 items-center gap-2">
			<ProductSwitcher />
			<Link
				to="/"
				aria-label="Invana, Home"
				className="flex items-center gap-1.5 rounded-control px-2 text-xl font-bold transition-opacity hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
			>
				{/* The mark is off for now: beside ☰ the header felt crowded. Uncomment it and its import to bring it back. */}
				{/* <InvanaMark className="size-6 shrink-0" /> */}
				Invana
			</Link>
			<Separator orientation="vertical" className="h-4" />
			<GraphSwitcher
				none={
					product.current === "agents" || product.current === "access"
						? "All Graphs"
						: "Choose a Graph"
				}
			/>
			{trail.length > 0 && (
				<>
					<Separator orientation="vertical" className="h-4" />
					<Breadcrumb className="min-w-0">
						<BreadcrumbList className="flex-nowrap gap-1.5 sm:gap-1.5">
							{trail.map((label, i) => (
								<Fragment key={label}>
									{i > 0 && <BreadcrumbSeparator>/</BreadcrumbSeparator>}
									<BreadcrumbItem className="whitespace-nowrap">
										{i === 0 || i === trail.length - 1 ? (
											<BreadcrumbPage className="font-semibold">
												{label}
											</BreadcrumbPage>
										) : (
											<span>{label}</span>
										)}
									</BreadcrumbItem>
								</Fragment>
							))}
						</BreadcrumbList>
					</Breadcrumb>
				</>
			)}
			<StaleBadge />
		</div>
	);
}

const none = () => undefined;

/** Opens and closes the assistant in the right region; off where no built-in answers. */
function AssistantButton() {
	const assistant = useAssistant();
	const on = !!assistant.builtin;
	return (
		<Tooltip>
			<TooltipTrigger asChild>
				<span>
					<Button
						variant={assistant.open ? "secondary" : "outline"}
						size="sm"
						disabled={!on}
						aria-pressed={assistant.open}
						className="text-primary"
						onClick={assistant.toggle}
					>
						<Bot />
						Assistant
					</Button>
				</span>
			</TooltipTrigger>
			<TooltipContent>
				{on ? "Assistant ⌘J" : "Open Explore, Model, Access or Agents to ask"}
			</TooltipContent>
		</Tooltip>
	);
}

/** The tree column's content: it calls its own hook, so pages with different tree hooks share one `Frame`. */
function TreeColumn({ useTree }: { useTree: () => TreeViewProps }) {
	return <TreeView {...useTree()} />;
}

/** One small id per column hook: a hook that changes remounts what calls it, so its order holds. */
const hookIds = new Map<unknown, number>();
function hookId(hook?: unknown): number {
	if (!hook) return 0;
	let id = hookIds.get(hook);
	if (id === undefined) {
		id = hookIds.size + 1;
		hookIds.set(hook, id);
	}
	return id;
}

/**
 * The layout for one views-column hook; remounted when that hook changes, so it keeps its order.
 * The tree hook may differ page to page inside it (`TreeColumn`), so moving between a product's
 * views never remounts the layout, which would drop the tree column's open state.
 */
function Frame({
	useNav,
	useTree,
	crumbs,
}: {
	useNav?: () => NavVerticalProps;
	useTree?: () => TreeViewProps;
	crumbs: string[];
}) {
	const nav = (useNav ?? none)();
	const [expanded, setExpanded] = useExpanded();
	const [treeHidden, setTreeHidden] = useTreeHidden();
	const account = useAccountNavItem();
	const { graph } = useParams();
	const assistant = useAssistant();
	const asst = useAssistantWidth(useWindowWidth());
	const [mainRef, mainWidth] = useWidth<HTMLDivElement>();
	const [panelRef, panelWidth] = useWidth<HTMLElement>();
	// What the frame folded on its own to keep the main content at MIN_MAIN; the person's own choices stay as they are.
	const [auto, setAuto] = useState<AutoFolded>({ tree: false, rail: false });
	const railOpen = expanded && !auto.rail;
	const treeShown = !!useTree && railOpen && !treeHidden && !auto.tree;
	// biome-ignore lint/correctness/useExhaustiveDependencies: the room is judged when the main content's width changes, which every fold changes too.
	useEffect(() => {
		if (!mainWidth) return;
		setAuto((now) => {
			const next = makeRoom({
				main: mainWidth,
				treeShown,
				railOpen,
				auto: now,
			});
			return next.tree === now.tree && next.rail === now.rail ? now : next;
		});
	}, [mainWidth]);
	const keepWidth = asst.keep;
	useEffect(() => {
		if (assistant.open && panelWidth > 0) keepWidth(panelWidth);
	}, [assistant.open, panelWidth, keepWidth]);

	return (
		<div className="flex h-screen flex-col">
			<EngineBanner />
			<AppLayoutV2
				className="h-auto min-h-0 flex-1"
				header={{
					className: "!h-[45px] px-2",
					left: <HeaderLeft crumbs={crumbs} />,
					right: (
						<div className="flex items-center gap-2">
							<Search />
							{graph && <RunningButton graph={graph} />}
							<SetupChip />
							<AssistantButton />
						</div>
					),
				}}
				footer={{
					className: "px-0",
					center: <StatusBar graph={graph} />,
				}}
				leftNav={
					nav
						? {
								...nav,
								className: "px-1.5",
								bottomNavItems: [...(nav.bottomNavItems ?? []), ...account],
								expanded: railOpen,
								onExpandedChange: (next: boolean) => {
									if (next) setAuto((now) => ({ ...now, rail: false }));
									setExpanded(next);
								},
								toggle: {
									expandIcon: PanelLeftOpen,
									collapseIcon: PanelLeftClose,
									expandLabel: "Expand",
									collapseLabel: "Collapse",
									shortcut: "⌘B",
								},
							}
						: undefined
				}
				treeHidden={treeHidden || auto.tree}
				onTreeHiddenChange={(hidden) => {
					if (!hidden) setAuto((now) => ({ ...now, tree: false }));
					setTreeHidden(hidden);
				}}
				leftSection={
					useTree
						? {
								defaultSize: "280px",
								content: <TreeColumn key={hookId(useTree)} useTree={useTree} />,
							}
						: undefined
				}
				mainSection={{
					content: (
						<div ref={mainRef} className="@container/main h-full">
							<Outlet />
						</div>
					),
				}}
				rightSection={
					assistant.open
						? {
								defaultSize: `${asst.width}px`,
								minSize: `${asst.bounds.min}px`,
								maxSize: `${asst.bounds.max}px`,
								content: (
									// Measures the kit's panel box (the parent), whose width is the one dragged.
									<div
										ref={(el) => panelRef(el?.parentElement ?? null)}
										className="h-full"
									>
										<AssistantPanel />
									</div>
								),
							}
						: undefined
				}
			/>
		</div>
	);
}

export function Shell() {
	const matches = useMatches();
	const handle = (m: (typeof matches)[number]) =>
		m.handle as ShellHandle | undefined;
	// The deepest route that names the columns; its rail hook keys the frame, so the hooks stay put within it.
	const owner = [...matches]
		.reverse()
		.find((m) => handle(m)?.navVertical || handle(m)?.treeView);
	const useNav = owner && handle(owner)?.navVertical;
	const useTree = owner && handle(owner)?.treeView;
	const names = useCrumbNames();
	const crumbs = matches
		.flatMap((m) => handle(m)?.crumb?.(m.params) ?? [])
		.map((c) => names[c] ?? c);
	const { graph } = useParams();
	return (
		<AssistantProvider graph={graph} page={crumbs.join(" › ")}>
			<PageStatusProvider>
				<Frame
					key={hookId(useNav)}
					useNav={useNav}
					useTree={useTree}
					crumbs={crumbs}
				/>
			</PageStatusProvider>
			<SettingsModal />
			<NewGraphDialog />
			{graph && <PlaceReporter graph={graph} />}
		</AssistantProvider>
	);
}
