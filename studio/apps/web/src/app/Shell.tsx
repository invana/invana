/**
 * The frame around every signed-in page, on `AppLayoutV2`, Settings over it.
 *
 * | Region | Holds |
 * |---|---|
 * | header | the product menu, the Graph and World pickers and the breadcrumb; ⌘K, loads running, the Assistant, the account |
 * | rightSection | the assistant (`AssistantPanel`), inside a Graph; ⌘J opens and closes it |
 * | leftNav · leftSection | the views column and the tree column, when the open route names them; the account at the column's foot |
 * | footer | the open Graph's status bar (`StatusBar`) |
 *
 * Inside a Graph it puts the reader's place as they move (`PlaceReporter`).
 *
 * A route names its left columns and its place in the breadcrumb through its
 * `handle`; each column is a hook named for the kit component it feeds:
 *
 *     {
 *       path: "/g/:graph/model",
 *       handle: { navVertical: useModelNavVertical, treeView: useModelTreeView },
 *       children: [{ path: "guardrails", handle: { crumb: () => ["Guardrails"] }, … }],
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
	Button,
	HeaderTrail,
	type HeaderTrailCrumb,
	type NavVerticalProps,
	ProductMenu,
	Tooltip,
	TooltipContent,
	TooltipTrigger,
	TreeView,
	type TreeViewProps,
} from "@invana/ui";
import {
	Hexagon,
	House,
	PanelLeftClose,
	PanelLeftOpen,
	Sparkles,
	Telescope,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import {
	Outlet,
	type Params,
	useLocation,
	useMatches,
	useNavigate,
	useParams,
} from "react-router";
import { AssistantPanel } from "@/assistant/AssistantPanel";
import { AssistantProvider, useAssistant } from "@/assistant/AssistantProvider";
import { NewGraphDialog } from "@/model/NewGraphDialog";
import { SettingsModal } from "@/settings/SettingsModal";
import { CommandMenu } from "./CommandMenu";
import { FullscreenToggle } from "./FullscreenToggle";
import { GraphSwitcher } from "./GraphSwitcher";
import { PlaceReporter } from "./placeQueries";
import { SetupChip } from "./Setup";
import { RunningButton, StatusBar, StatusBarEnd } from "./StatusBar";
import { UserMenu, useAccountNavItem } from "./UserMenu";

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

/** The product menu: Home, then Explore and Model, each on the open graph, or Home outside one. */
function useProducts() {
	const { pathname } = useLocation();
	const { graph } = useParams();
	const navigate = useNavigate();
	const inModel = /^\/g\/[^/]+\/model/.test(pathname);
	const inExplore = /^\/g\/[^/]+\/explore/.test(pathname);
	return [
		{
			label: "Invana",
			items: [
				{
					key: "home",
					name: "Home",
					description: "Where to start",
					icon: House,
					current: pathname === "/",
					onSelect: () => navigate("/"),
				},
				{
					key: "explore",
					name: "Explore",
					description: "Boards of the data, laid out by the assistant",
					icon: Telescope,
					current: inExplore,
					onSelect: () => navigate(graph ? `/g/${graph}/explore` : "/"),
				},
				{
					key: "model",
					name: "Model",
					description: "Types, stitches, worlds and guardrails",
					icon: Hexagon,
					current: inModel,
					onSelect: () => navigate(graph ? `/g/${graph}/model` : "/"),
				},
			],
		},
	];
}

const none = () => undefined;

/** Opens and closes the assistant in the right region; inside a Graph only. */
function AssistantButton() {
	const assistant = useAssistant();
	const inGraph = !!assistant.graph;
	return (
		<Tooltip>
			<TooltipTrigger asChild>
				<span>
					<Button
						variant={assistant.open ? "secondary" : "outline"}
						size="sm"
						disabled={!inGraph}
						aria-pressed={assistant.open}
						className="text-primary"
						onClick={assistant.toggle}
					>
						<Sparkles />
						Assistant
					</Button>
				</span>
			</TooltipTrigger>
			<TooltipContent>
				{inGraph ? "Assistant ⌘J" : "Open a Graph to ask the assistant"}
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
	crumbs: HeaderTrailCrumb[];
}) {
	const nav = (useNav ?? none)();
	const [expanded, setExpanded] = useExpanded();
	const [treeHidden, setTreeHidden] = useTreeHidden();
	const products = useProducts();
	const account = useAccountNavItem();
	const { graph } = useParams();
	const assistant = useAssistant();

	return (
		<AppLayoutV2
			header={{
				className: "!h-10 px-2",
				left: (
					<HeaderTrail
						brand={
							<span className="flex items-center gap-2">
								<ProductMenu title="Invana" groups={products} />
								<GraphSwitcher />
								<SetupChip />
							</span>
						}
						crumbs={crumbs}
					/>
				),
				right: (
					<div className="flex items-center gap-2">
						<CommandMenu />
						{graph && <RunningButton graph={graph} />}
						<AssistantButton />
						{!nav && <UserMenu />}
						<FullscreenToggle />
					</div>
				),
			}}
			footer={{
				className: "px-0",
				left: <StatusBar graph={graph} />,
				right: <StatusBarEnd graph={graph} />,
			}}
			leftNav={
				nav
					? {
							...nav,
							bottomNavItems: [...(nav.bottomNavItems ?? []), ...account],
							expanded,
							onExpandedChange: setExpanded,
							toggle: {
								expandIcon: PanelLeftOpen,
								collapseIcon: PanelLeftClose,
								expandLabel: "Expand ⌘B",
								collapseLabel: "Collapse ⌘B",
							},
						}
					: undefined
			}
			treeHidden={treeHidden}
			onTreeHiddenChange={setTreeHidden}
			leftSection={
				useTree
					? {
							defaultSize: "280px",
							content: <TreeColumn key={hookId(useTree)} useTree={useTree} />,
						}
					: undefined
			}
			mainSection={{ content: <Outlet /> }}
			rightSection={
				assistant.open
					? {
							defaultSize: "400px",
							minSize: "320px",
							maxSize: "640px",
							content: <AssistantPanel />,
						}
					: undefined
			}
		/>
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
	const crumbs = matches.flatMap((m) =>
		(handle(m)?.crumb?.(m.params) ?? []).map((label) => ({ label })),
	);
	const { graph } = useParams();
	return (
		<AssistantProvider
			graph={graph}
			page={crumbs.map((c) => c.label).join(" › ")}
		>
			<Frame
				key={hookId(useNav)}
				useNav={useNav}
				useTree={useTree}
				crumbs={crumbs}
			/>
			<SettingsModal />
			<NewGraphDialog />
			{graph && <PlaceReporter graph={graph} />}
		</AssistantProvider>
	);
}
